"""Panel de monitorización OPC UA de la línea de paletización."""

from __future__ import annotations

import asyncio
import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from asyncua import Client, ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = os.getenv("OPCUA_ENDPOINT", "opc.tcp://localhost:4850/middleware/supervision")
PROJECT_NS = os.getenv("OPCUA_NAMESPACE", "http://upv.es/paletizacion")
PACKML_NS = "http://opcfoundation.org/UA/PackML/"
DI_NS = "http://opcfoundation.org/UA/DI/"
ROBOTICS_NS = "http://opcfoundation.org/UA/Robotics/"
HISTORY_LIMIT = 300

# (objeto, BrowseName, namespace URI). Las variables estándar usan el
# namespace de su Companion Specification; las propias del proyecto, el suyo.
NODES = {
    "estado_global": ("Supervision1", "EstadoGlobalProduccion", PROJECT_NS),
    "rendimiento_cajas_hora": ("Supervision1", "RendimientoCajasHora", PROJECT_NS),
    "rendimiento_pales_hora": ("Supervision1", "RendimientoPalesHora", PROJECT_NS),
    "eficiencia": ("Supervision1", "EficienciaLinea", PROJECT_NS),
    "causa_alerta": ("Supervision1", "CausaAlerta", PROJECT_NS),
    "hora_simulada": ("Supervision1", "HoraSimulada", PROJECT_NS),
    "ultima_accion": ("Supervision1", "UltimaAccionControl", PROJECT_NS),
    "conexion_plc": ("Supervision1", "ConexionPLC", PROJECT_NS),
    "conexion_cinta": ("Supervision1", "ConexionCinta", PROJECT_NS),
    "conexion_robot": ("Supervision1", "ConexionRobot", PROJECT_NS),
    "estado_linea": ("Linea1", "CurrentState", PACKML_NS),
    "pales_completados": ("Linea1", "ProdProcessedCount", PACKML_NS),
    "stop_reason": ("Linea1", "StopReason", PACKML_NS),
    "pale_disponible": ("Linea1", "PaleDisponible", PROJECT_NS),
    "tipo_caja_lote": ("Linea1", "TipoCajaLote", PROJECT_NS),
    "salud_plc": ("Linea1", "DeviceHealth", DI_NS),
    "velocidad": ("Cinta1", "VelocidadActual", PROJECT_NS),
    "estado_marcha": ("Cinta1", "EstadoMarcha", PROJECT_NS),
    "acumulacion": ("Cinta1", "NivelAcumulacion", PROJECT_NS),
    "salud_cinta": ("Cinta1", "DeviceHealth", DI_NS),
    "estado_robot": ("Robot1", "EstadoRobot", PROJECT_NS),
    "cajas_paletizadas": ("Robot1", "CajasPaletizadas", PROJECT_NS),
    "cajas_en_pale": ("Robot1", "CajasEnPaleActual", PROJECT_NS),
    "capa_actual": ("Robot1", "CapaActual", PROJECT_NS),
    "progreso_pale": ("Robot1", "ProgresoPale", PROJECT_NS),
    "tiempo_ciclo": ("Robot1", "TiempoCicloCaja", PROJECT_NS),
    "posicion_robot": ("Robot1", "ActualPosition", ROBOTICS_NS),
    "categoria_robot": ("Robot1", "MotionDeviceCategory", ROBOTICS_NS),
    "robot_en_control": ("Robot1", "InControl", ROBOTICS_NS),
    "salud_robot": ("Robot1", "DeviceHealth", DI_NS),
    "patron_activo": ("Robot1", "PatronActivo", PROJECT_NS),
}
OBJECTS = ("Supervision1", "Linea1", "Cinta1", "Robot1")
HISTORY_NODES = (
    "rendimiento_cajas_hora",
    "rendimiento_pales_hora",
    "eficiencia",
    "velocidad",
    "acumulacion",
    "pales_completados",
    "cajas_paletizadas",
)


async def crear_cliente(usuario: str, contrasena: str) -> Client:
    """Prepara una conexión cifrada con certificados locales."""
    cert = ROOT / "pki/own/certs/client_cert.der"
    key = ROOT / "pki/own/private/client_key.pem"
    server_cert = ROOT / "pki/own/certs/server_cert.der"
    for path in (cert, key, server_cert):
        if not path.is_file():
            raise FileNotFoundError(f"Falta el certificado requerido: {path.relative_to(ROOT)}")

    client = Client(url=ENDPOINT, timeout=5)
    client.set_user(usuario)
    client.set_password(contrasena)
    await client.set_security(
        SecurityPolicyBasic256Sha256,
        certificate=str(cert),
        private_key=str(key),
        server_certificate=str(server_cert),
    )
    return client


async def leer_planta(usuario: str, contrasena: str) -> dict[str, Any]:
    """Lee nodos actuales y alarmas recientes del middleware OPC UA."""
    client = await crear_cliente(usuario, contrasena)
    async with client:
        project_idx = await client.get_namespace_index(PROJECT_NS)
        groups = {
            name: await client.nodes.objects.get_child([f"{project_idx}:{name}"])
            for name in OBJECTS
        }

        salud_enum = {
            0: "NORMAL",
            1: "FAILURE",
            2: "CHECK_FUNCTION",
            3: "OFF_SPEC",
            4: "MAINTENANCE_REQUIRED",
        }

        async def leer_nodo(field: str):
            group, browse_name, namespace_uri = NODES[field]
            node_id = os.getenv(f"NODE_{field.upper()}")
            try:
                if node_id:
                    node = client.get_node(node_id)
                else:
                    ns_idx = await client.get_namespace_index(namespace_uri)
                    node = await groups[group].get_child([f"{ns_idx}:{browse_name}"])
                val = await node.read_value()
                if field in ("salud_plc", "salud_cinta", "salud_robot") and isinstance(val, int) and not isinstance(val, bool):
                    return salud_enum.get(val, str(val))
                return val
            except Exception:
                # Un nodo opcional que aún no publique el middleware no tumba el panel.
                return None

        values = await asyncio.gather(*(leer_nodo(field) for field in NODES))
        datos = dict(zip(NODES, values))

        try:
            sup = groups["Supervision1"]
            ahora = datetime.now(timezone.utc)
            datos["alarmas_recientes"] = await sup.read_event_history(
                starttime=ahora - timedelta(minutes=5),
                endtime=ahora,
                numvalues=100,
                evtypes=ua.ObjectIds.OffNormalAlarmType,
            )
            datos["error_eventos"] = None
        except Exception as error:
            datos["alarmas_recientes"] = []
            datos["error_eventos"] = str(error)
        return datos


async def leer_historico(
    usuario: str, contrasena: str, horas: int = 24
) -> tuple[pd.DataFrame, list[dict[str, Any]], list[str]]:
    """Lee muestras y alarmas pasadas usando HistoryRead del servidor OPC UA."""
    client = await crear_cliente(usuario, contrasena)
    ahora = datetime.now(timezone.utc)
    desde = ahora - timedelta(hours=horas)
    async with client:
        project_idx = await client.get_namespace_index(PROJECT_NS)
        groups = {
            name: await client.nodes.objects.get_child([f"{project_idx}:{name}"])
            for name in OBJECTS
        }

        async def leer_muestras(field: str):
            group, browse_name, namespace_uri = NODES[field]
            ns_idx = await client.get_namespace_index(namespace_uri)
            node = await groups[group].get_child([f"{ns_idx}:{browse_name}"])
            return await node.read_raw_history(
                starttime=desde,
                endtime=ahora,
                numvalues=HISTORY_LIMIT,
                return_bounds=False,
            )

        muestras: list[dict[str, Any]] = []
        errores: list[str] = []
        for field in HISTORY_NODES:
            try:
                valores = await leer_muestras(field)
                for dato in valores:
                    timestamp = dato.SourceTimestamp or dato.ServerTimestamp
                    value = dato.Value.Value if dato.Value else None
                    if timestamp is not None and value is not None:
                        muestras.append(
                            {"Hora": timestamp, NODES[field][1]: value}
                        )
            except Exception as error:
                errores.append(f"{NODES[field][1]}: {error}")

        eventos: list[dict[str, Any]] = []
        try:
            sup = groups["Supervision1"]
            rows = await sup.read_event_history(
                starttime=desde,
                endtime=ahora,
                numvalues=500,
                evtypes=ua.ObjectIds.OffNormalAlarmType,
            )
            for event in rows:
                eventos.append(
                    {
                        "Hora": _campo_evento(event, "Time"),
                        "Origen": _campo_evento(event, "SourceName"),
                        "Mensaje": _campo_evento(event, "Message"),
                        "Severidad": _campo_evento(event, "Severity"),
                        "Activa": _campo_evento(event, "ActiveState"),
                        "Reconocida": _campo_evento(event, "AckedState"),
                        "Retain": _campo_evento(event, "Retain"),
                    }
                )
        except Exception as error:
            errores.append(f"Eventos OPC UA: {error}")

    df = pd.DataFrame(muestras)
    if not df.empty:
        df = df.sort_values("Hora").groupby("Hora", as_index=False).first()
        df = df.set_index("Hora")
    return df, eventos, errores


def demo() -> dict[str, Any]:
    """Devuelve valores ficticios para enseñar la pantalla sin servidores."""
    robot = random.choice(("PICKING", "PLACING", "WAITING_BOX"))
    return {
        "estado_global": "DEGRADED" if robot == "WAITING_BOX" else "OPTIMAL",
        "rendimiento_cajas_hora": random.randint(250, 360),
        "rendimiento_pales_hora": round(random.uniform(20, 30), 1),
        "eficiencia": round(random.uniform(82, 98), 1),
        "causa_alerta": "Robot esperando cajas" if robot == "WAITING_BOX" else "Sin alertas",
        "hora_simulada": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "ultima_accion": "Ninguna",
        "conexion_plc": True,
        "conexion_cinta": True,
        "conexion_robot": True,
        "estado_linea": "Execute",
        "pales_completados": 24,
        "stop_reason": "",
        "pale_disponible": True,
        "tipo_caja_lote": "Caja_Tipo_A",
        "salud_plc": "NORMAL",
        "velocidad": round(random.uniform(0.7, 1.2), 2),
        "estado_marcha": True,
        "acumulacion": round(random.uniform(15, 55), 1),
        "salud_cinta": "NORMAL",
        "estado_robot": robot,
        "cajas_paletizadas": 120,
        "cajas_en_pale": 8,
        "capa_actual": 2,
        "progreso_pale": 66.7,
        "tiempo_ciclo": 10.2,
        "posicion_robot": [0.0] * 6,
        "categoria_robot": "Articulated",
        "robot_en_control": True,
        "salud_robot": "NORMAL",
        "patron_activo": "Patron_A",
        "alarmas_recientes": [],
    }


def _texto(value: Any) -> Any:
    """Devuelve el texto de un LocalizedText de OPC UA si corresponde."""
    return getattr(value, "Text", value)


def _campo_evento(event: Any, name: str) -> Any:
    """Lee campos simples y subcampos Id de los estados OPC UA A&C."""
    value = getattr(event, name, None)
    if value is None and name in ("ActiveState", "AckedState"):
        value = getattr(event, f"{name}/Id", None)
    return _texto(value)


def mostrar(value: Any, unidad: str = "") -> str:
    value = _texto(value)
    return "—" if value is None else f"{value}{unidad}"


def mostrar_alarmas(eventos: list[Any]) -> None:
    if not eventos:
        st.caption("No hay alarmas A&C recientes.")
        return
    st.markdown("**Alarmas y eventos A&C recientes**")
    filas = []
    for event in eventos:
        filas.append(
            {
                "Hora": _campo_evento(event, "Time"),
                "Origen": _campo_evento(event, "SourceName"),
                "Mensaje": _campo_evento(event, "Message"),
                "Severidad": _campo_evento(event, "Severity"),
                "Activa": _campo_evento(event, "ActiveState"),
                "Reconocida": _campo_evento(event, "AckedState"),
                "Retain": _campo_evento(event, "Retain"),
            }
        )
    st.dataframe(pd.DataFrame(filas), hide_index=True, use_container_width=True)


st.set_page_config(page_title="Paletización | Panel de control", page_icon="📦", layout="wide")
st.title("Panel de control · Línea de paletización")
st.caption("Monitorización en tiempo real del sistema OPC UA")

with st.sidebar:
    st.header("Conexión OPC UA")
    modo = st.radio("Origen de datos", ["Servidor OPC UA", "Demo (datos ficticios)"])
    usuario = st.text_input("Usuario", value="operador")
    contrasena = st.text_input("Contraseña", type="password")
    st.caption(f"Endpoint: {ENDPOINT}")
    st.caption("La conexión OPC UA usa canal cifrado y certificados locales.")


@st.fragment(run_every="2s")
def panel():
    if modo == "Demo (datos ficticios)":
        datos = demo()
        st.info("MODO DEMO: los valores son ficticios, no son datos de la planta.")
    elif not contrasena:
        st.warning("Introduce la contraseña del usuario OPC UA en el panel lateral.")
        return
    else:
        try:
            datos = asyncio.run(leer_planta(usuario, contrasena))
            st.success("Conectado al middleware OPC UA")
        except Exception as error:
            st.error(f"No se pudo conectar al middleware: {error}")
            return

    estado = str(_texto(datos.get("estado_global")) or "SIN DATOS").upper()
    descripciones = {
        "OPTIMAL": ("✅", "Producción óptima"),
        "DEGRADED": ("⚠️", "Producción degradada"),
        "BOTTLENECK": ("🚨", "Cuello de botella"),
        "STOPPED": ("🛑", "Línea parada"),
    }
    icono, texto = descripciones.get(estado, ("⚪", "Estado sin datos"))
    if estado == "OPTIMAL":
        st.success(f"{icono} {texto} · {estado}")
    elif estado == "DEGRADED":
        st.warning(f"{icono} {texto} · {estado}")
    elif estado in ("BOTTLENECK", "STOPPED"):
        st.error(f"{icono} {texto} · {estado}")
    else:
        st.info(f"{icono} {texto} · {estado}")

    st.markdown(f"**Causa:** {mostrar(datos.get('causa_alerta'))}")
    st.markdown(f"**Hora:** {mostrar(datos.get('hora_simulada'))}")
    mostrar_alarmas(datos.get("alarmas_recientes", []))
    if datos.get("error_eventos"):
        st.caption("El middleware aún no ofrece el histórico de eventos A&C.")

    st.subheader("Rendimiento")
    a, b, c = st.columns(3)
    a.metric("Cajas por hora", mostrar(datos.get("rendimiento_cajas_hora")))
    b.metric("Palés por hora", mostrar(datos.get("rendimiento_pales_hora")))
    c.metric("Eficiencia", mostrar(datos.get("eficiencia"), "%"))

    st.subheader("Estado de planta")
    a, b, c, d = st.columns(4)
    a.metric("Robot", mostrar(datos.get("estado_robot")))
    b.metric("Línea (PackML)", mostrar(datos.get("estado_linea")))
    c.metric("Cinta", "En marcha" if datos.get("estado_marcha") else "Parada")
    d.metric("Cajas paletizadas", mostrar(datos.get("cajas_paletizadas")))
    a, b, c, d = st.columns(4)
    a.metric("Velocidad", mostrar(datos.get("velocidad"), " m/s"))
    b.metric("Acumulación", mostrar(datos.get("acumulacion"), "%"))
    c.metric("Palés completados", mostrar(datos.get("pales_completados")))
    d.metric("Salud cinta (DI)", mostrar(datos.get("salud_cinta")))

    with st.expander("Detalles de Companion Specs"):
        a, b, c = st.columns(3)
        a.metric("Salud línea (DI)", mostrar(datos.get("salud_plc")))
        b.metric("MotionDeviceCategory", mostrar(datos.get("categoria_robot")))
        c.metric("Robot en control", mostrar(datos.get("robot_en_control")))
        st.write(f"Motivo de parada (PackML): {mostrar(datos.get('stop_reason'))}")
        st.write(f"Palé disponible: {mostrar(datos.get('pale_disponible'))}")
        st.write(f"Posición actual del robot (Robotics): {mostrar(datos.get('posicion_robot'))}")
        st.write(f"Salud robot (DI): {mostrar(datos.get('salud_robot'))}")
        st.write(f"Tipo de caja: {mostrar(datos.get('tipo_caja_lote'))}")
        st.write(f"Última acción automática: {mostrar(datos.get('ultima_accion'))}")
        st.write(f"Cajas en palé actual: {mostrar(datos.get('cajas_en_pale'))}")
        st.write(f"Capa actual: {mostrar(datos.get('capa_actual'))}")
        st.write(f"Ciclo por caja: {mostrar(datos.get('tiempo_ciclo'), ' s')}")
        st.write(f"Progreso del palé: {mostrar(datos.get('progreso_pale'), '%')}")
        st.write(f"Patrón activo: {mostrar(datos.get('patron_activo'))}")

    st.subheader("Conexión de los servidores fuente")
    a, b, c = st.columns(3)
    a.write("PLC: 🟢 conectado" if datos.get("conexion_plc") else "PLC: 🔴 desconectado")
    b.write("Cinta: 🟢 conectada" if datos.get("conexion_cinta") else "Cinta: 🔴 desconectada")
    c.write("Robot: 🟢 conectado" if datos.get("conexion_robot") else "Robot: 🔴 desconectado")


panel()

st.subheader("Histórico nativo OPC UA")
st.caption("Los datos y eventos se consultan directamente mediante HistoryRead en el servidor 4850.")
horas = st.selectbox("Periodo", [1, 6, 24, 72], index=2, format_func=lambda n: f"Últimas {n} h")
if st.button("Consultar histórico OPC UA", type="primary"):
    if modo != "Servidor OPC UA":
        st.warning("Selecciona Servidor OPC UA para consultar el histórico real.")
    elif not contrasena:
        st.warning("Introduce la contraseña OPC UA en el panel lateral.")
    else:
        try:
            with st.spinner("Consultando histórico del middleware..."):
                muestras, eventos, errores = asyncio.run(leer_historico(usuario, contrasena, horas))
            st.session_state["historico_opcua"] = muestras
            st.session_state["eventos_historicos_opcua"] = eventos
            st.session_state["errores_historico_opcua"] = errores
        except Exception as error:
            st.error(f"No se pudo consultar el histórico OPC UA: {error}")

if "historico_opcua" in st.session_state:
    muestras = st.session_state["historico_opcua"]
    eventos = st.session_state.get("eventos_historicos_opcua", [])
    errores = st.session_state.get("errores_historico_opcua", [])
    if muestras.empty:
        st.info("El servidor no ha devuelto muestras históricas para este periodo.")
    else:
        st.line_chart(muestras)
        st.download_button(
            "Descargar datos históricos CSV",
            muestras.to_csv().encode("utf-8"),
            file_name="historico_opcua.csv",
            mime="text/csv",
        )
    st.markdown("**Eventos y alarmas pasados (OPC UA A&C)**")
    if eventos:
        st.dataframe(pd.DataFrame(eventos), hide_index=True, use_container_width=True)
    else:
        st.caption("No hay eventos históricos devueltos por el middleware.")
    if errores:
        st.caption("Algunos nodos todavía no tienen histórico habilitado en el middleware.")
