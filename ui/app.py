"""Panel de monitorización OPC UA para la línea de paletización (T2.10)."""

from __future__ import annotations

import asyncio
import os
import random
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from asyncua import Client
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = os.getenv(
    "OPCUA_ENDPOINT",
    "opc.tcp://localhost:4850/middleware/supervision",
)
NAMESPACE_URI = os.getenv("OPCUA_NAMESPACE", "http://upv.es/paletizacion")
HISTORY_LIMIT = 300

# Los objetos y variables coinciden con middleware/supervision_server.py.
NODES = {
    "estado_global": ("Supervision1", "EstadoGlobalProduccion"),
    "rendimiento_cajas_hora": ("Supervision1", "RendimientoCajasHora"),
    "rendimiento_pales_hora": ("Supervision1", "RendimientoPalesHora"),
    "eficiencia": ("Supervision1", "EficienciaLinea"),
    "alerta_activa": ("Supervision1", "AlertaActiva"),
    "nivel_alerta": ("Supervision1", "NivelAlerta"),
    "causa_alerta": ("Supervision1", "CausaAlerta"),
    "hora_simulada": ("Supervision1", "HoraSimulada"),
    "ultima_accion": ("Supervision1", "UltimaAccionControl"),
    "conexion_plc": ("Supervision1", "ConexionPLC"),
    "conexion_cinta": ("Supervision1", "ConexionCinta"),
    "conexion_robot": ("Supervision1", "ConexionRobot"),
    "estado_linea": ("Linea1", "EstadoLinea"),
    "pales_completados": ("Linea1", "PalesCompletados"),
    "pale_disponible": ("Linea1", "PaleDisponible"),
    "tipo_caja_lote": ("Linea1", "TipoCajaLote"),
    "alarma_activa": ("Linea1", "AlarmaActiva"),
    "codigo_alarma": ("Linea1", "CodigoAlarma"),
    "mensaje_alarma": ("Linea1", "MensajeAlarma"),
    "velocidad": ("Cinta1", "VelocidadActual"),
    "estado_marcha": ("Cinta1", "EstadoMarcha"),
    "sensor_presencia": ("Cinta1", "SensorPresenciaToma"),
    "acumulacion": ("Cinta1", "NivelAcumulacion"),
    "estado_robot": ("Robot1", "EstadoRobot"),
    "cajas_paletizadas": ("Robot1", "CajasPaletizadas"),
    "cajas_en_pale": ("Robot1", "CajasEnPaleActual"),
    "capa_actual": ("Robot1", "CapaActual"),
    "progreso_pale": ("Robot1", "ProgresoPale"),
    "tiempo_ciclo": ("Robot1", "TiempoCicloCaja"),
    "posicion_ejes": ("Robot1", "PosicionEjes"),
    "patron_activo": ("Robot1", "PatronActivo"),
}
OBJECTS = ("Supervision1", "Linea1", "Cinta1", "Robot1")


async def leer_planta(usuario: str, contrasena: str) -> dict[str, Any]:
    """Conecta con seguridad al servidor 4850 y lee el árbol consolidado."""
    client_cert = ROOT / "pki/own/certs/client_cert.der"
    client_key = ROOT / "pki/own/private/client_key.pem"
    server_cert = ROOT / "pki/own/certs/server_cert.der"
    for path in (client_cert, client_key, server_cert):
        if not path.is_file():
            raise FileNotFoundError(
                f"Falta el certificado requerido: {path.relative_to(ROOT)}"
            )

    client = Client(url=ENDPOINT, timeout=5)
    client.set_user(usuario)
    client.set_password(contrasena)
    await client.set_security(
        SecurityPolicyBasic256Sha256,
        certificate=str(client_cert),
        private_key=str(client_key),
        server_certificate=str(server_cert),
    )

    async with client:
        idx = await client.get_namespace_index(NAMESPACE_URI)
        objects = client.nodes.objects
        group_nodes = {
            name: await objects.get_child([f"{idx}:{name}"])
            for name in OBJECTS
        }

        async def read_one(field: str, location: tuple[str, str]):
            group, variable = location
            node_id = os.getenv(f"NODE_{field.upper()}")
            try:
                node = (
                    client.get_node(node_id)
                    if node_id
                    else await group_nodes[group].get_child([f"{idx}:{variable}"])
                )
                return await node.read_value()
            except Exception:
                return None

        names = list(NODES)
        values = await asyncio.gather(
            *(read_one(name, NODES[name]) for name in names)
        )
        return dict(zip(names, values))


def demo() -> dict[str, Any]:
    """Datos inventados para mostrar el panel cuando no hay servidores."""
    n = st.session_state.get("demo_count", 0)
    st.session_state.demo_count = n + 1
    estado_robot = random.choice(("PICKING", "PLACING", "WAITING_BOX"))
    bloqueada = estado_robot == "WAITING_BOX"
    return {
        "estado_global": "DEGRADED" if bloqueada else "OPTIMAL",
        "rendimiento_cajas_hora": random.randint(250, 360),
        "rendimiento_pales_hora": round(random.uniform(20, 30), 1),
        "eficiencia": round(random.uniform(82, 98), 1),
        "alerta_activa": bloqueada,
        "nivel_alerta": "WARNING" if bloqueada else "NONE",
        "causa_alerta": "Robot esperando cajas" if bloqueada else "Sin alertas",
        "hora_simulada": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "ultima_accion": "Ninguna",
        "conexion_plc": True,
        "conexion_cinta": True,
        "conexion_robot": True,
        "estado_linea": "RUNNING",
        "pales_completados": n // 10,
        "pale_disponible": True,
        "tipo_caja_lote": "Caja_Tipo_A",
        "alarma_activa": False,
        "codigo_alarma": 0,
        "mensaje_alarma": "",
        "velocidad": round(random.uniform(0.7, 1.2), 2),
        "estado_marcha": True,
        "sensor_presencia": True,
        "acumulacion": round(random.uniform(15, 55), 1),
        "estado_robot": estado_robot,
        "cajas_paletizadas": n * 2 + 8,
        "cajas_en_pale": n % 12,
        "capa_actual": n % 3 + 1,
        "progreso_pale": round((n % 12) / 12 * 100, 1),
        "tiempo_ciclo": round(random.uniform(8, 12), 2),
        "posicion_ejes": [0.0] * 6,
        "patron_activo": "Patron_A",
    }


def mostrar(valor: Any, unidad: str = "") -> str:
    return "—" if valor is None else f"{valor}{unidad}"


st.set_page_config(
    page_title="Paletización | Panel de control",
    page_icon="📦",
    layout="wide",
)
st.title("Panel de control · Línea de paletización")
st.caption("Monitorización en tiempo real del sistema OPC UA")

with st.sidebar:
    st.header("Conexión OPC UA")
    modo = st.radio("Origen de datos", ["Servidor OPC UA", "Demo (datos ficticios)"])
    usuario = st.text_input("Usuario", value="operador")
    contrasena = st.text_input("Contraseña", type="password")
    st.caption(f"Endpoint: {ENDPOINT}")
    st.caption("El modo OPC UA usa canal cifrado y certificados locales.")


@st.fragment(run_every="2s")
def panel():
    if modo == "Demo (datos ficticios)":
        datos = demo()
        st.info("MODO DEMO: los valores son ficticios, no son datos de la planta.")
    elif not contrasena:
        datos = {}
        st.warning("Introduce la contraseña del usuario OPC UA en el panel lateral.")
    else:
        try:
            datos = asyncio.run(leer_planta(usuario, contrasena))
            st.success("Conectado al middleware OPC UA")
        except Exception as error:
            datos = {}
            st.error(f"No se pudo conectar al middleware: {error}")

    if not datos:
        st.caption("El panel se actualizará automáticamente cuando haya conexión.")
        return

    estado = str(datos.get("estado_global") or "SIN DATOS").upper()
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

    st.markdown(f"**Causa:** {datos.get('causa_alerta') or 'El middleware no publica el motivo.'}")
    st.markdown(f"**Hora simulada:** {mostrar(datos.get('hora_simulada'))}")

    if datos.get("alarma_activa"):
        st.error(
            f"Alarma del PLC · código {mostrar(datos.get('codigo_alarma'))} · "
            f"{datos.get('mensaje_alarma') or 'Sin mensaje'}"
        )

    st.subheader("Rendimiento")
    a, b, c = st.columns(3)
    a.metric("Cajas por hora", mostrar(datos.get("rendimiento_cajas_hora")))
    b.metric("Palés por hora", mostrar(datos.get("rendimiento_pales_hora")))
    c.metric("Eficiencia", mostrar(datos.get("eficiencia"), "%"))

    st.subheader("Estado de planta")
    a, b, c, d = st.columns(4)
    a.metric("Robot", mostrar(datos.get("estado_robot")))
    b.metric("Línea", mostrar(datos.get("estado_linea")))
    c.metric("Cinta", "En marcha" if datos.get("estado_marcha") else "Parada")
    d.metric("Cajas paletizadas", mostrar(datos.get("cajas_paletizadas")))
    a, b, c, d = st.columns(4)
    a.metric("Velocidad", mostrar(datos.get("velocidad"), " m/s"))
    b.metric("Acumulación", mostrar(datos.get("acumulacion"), "%"))
    c.metric("Palés completados", mostrar(datos.get("pales_completados")))
    d.metric(
        "Sensor de toma",
        "Caja presente" if datos.get("sensor_presencia") else "Vacío",
    )

    with st.expander("Detalles del robot y de la línea"):
        a, b, c = st.columns(3)
        a.metric("Cajas en palé actual", mostrar(datos.get("cajas_en_pale")))
        b.metric("Capa actual", mostrar(datos.get("capa_actual")))
        c.metric("Ciclo por caja", mostrar(datos.get("tiempo_ciclo"), " s"))
        progreso = datos.get("progreso_pale")
        if isinstance(progreso, (float, int)):
            st.write(f"Progreso del palé: {progreso:.1f}%")
            st.progress(max(0.0, min(1.0, progreso / 100.0)))
        st.write(f"Patrón activo: {mostrar(datos.get('patron_activo'))}")
        st.write(f"Tipo de caja: {mostrar(datos.get('tipo_caja_lote'))}")
        st.write(f"Última acción automática: {mostrar(datos.get('ultima_accion'))}")
        ejes = datos.get("posicion_ejes")
        if ejes is not None:
            st.write("Posición de ejes: " + ", ".join(str(x) for x in ejes))

    st.subheader("Conexión de los servidores fuente")
    a, b, c = st.columns(3)
    a.write("PLC: 🟢 conectado" if datos.get("conexion_plc") else "PLC: 🔴 desconectado")
    b.write("Cinta: 🟢 conectada" if datos.get("conexion_cinta") else "Cinta: 🔴 desconectada")
    c.write("Robot: 🟢 conectado" if datos.get("conexion_robot") else "Robot: 🔴 desconectado")

    if "historial" not in st.session_state:
        st.session_state.historial = []
    st.session_state.historial.append(
        {
            "Hora": datetime.now().strftime("%H:%M:%S"),
            "Acumulación (%)": datos.get("acumulacion"),
            "Velocidad (m/s)": datos.get("velocidad"),
            "Cajas por hora": datos.get("rendimiento_cajas_hora"),
            "Cajas paletizadas": datos.get("cajas_paletizadas"),
        }
    )
    st.session_state.historial = st.session_state.historial[-HISTORY_LIMIT:]
    tabla = pd.DataFrame(st.session_state.historial).set_index("Hora")

    st.subheader("Histórico de producción")
    a, b = st.columns(2)
    a.markdown("**Cinta**")
    a.line_chart(tabla[["Acumulación (%)", "Velocidad (m/s)"]])
    b.markdown("**Producción**")
    b.line_chart(tabla[["Cajas por hora", "Cajas paletizadas"]])
    st.download_button(
        "Descargar histórico CSV",
        tabla.to_csv().encode("utf-8"),
        file_name="historico_panel.csv",
        mime="text/csv",
    )


panel()
