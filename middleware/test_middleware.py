"""Prueba de integración extremo a extremo del Middleware OPC UA (T2.7–T2.9 + T3.0b).

Valida en vivo contra servers/plc_linea.py (4841) y servers/cinta_sensores.py (4842):
1. Arranque del servidor 4850 con modelo XML, Companion Specs, seguridad Basic256Sha256 y RBAC.
2. Lectura de los nuevos nodos estándar (PackML:CurrentState, PackML:ProdProcessedCount,
   PackML:StopReason, DI:DeviceHealth, Robotics:ActualPosition, MotionDeviceCategory, InControl).
3. Inyección de atasco en Cinta -> detección DEGRADED/BOTTLENECK + control bidireccional
   (AjustarVelocidad y PararLinea) + recepción de eventos Alarms & Conditions (OffNormalAlarmType).
4. Consultas al Histórico nativo OPC UA en 4850: read_raw_history() y read_event_history().
5. Generación del histórico CSV en middleware/historico_produccion.csv.
"""

from __future__ import annotations

import asyncio
import csv
import os
import sys
from datetime import datetime, timedelta, timezone

from asyncua import Client, ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MW_URL = "opc.tcp://localhost:4850/middleware/supervision"
NS_URI = "http://upv.es/paletizacion"
PACKML_NS = "http://opcfoundation.org/UA/PackML/"
DI_NS = "http://opcfoundation.org/UA/DI/"
ROBOTICS_NS = "http://opcfoundation.org/UA/Robotics/"
CSV_PATH = os.path.join(REPO_ROOT, "middleware", "historico_produccion.csv")


def _text(val) -> str:
    return getattr(val, "Text", val) if val is not None else ""


class EventCollector:
    def __init__(self) -> None:
        self.events = []

    def event_notification(self, event) -> None:
        self.events.append(event)
        msg = _text(getattr(event, "Message", ""))
        active = _text(getattr(event, "ActiveState", ""))
        acked = _text(getattr(event, "AckedState", ""))
        cond = _text(getattr(event, "ConditionName", ""))
        retain = getattr(event, "Retain", None)
        print(
            f"  [A&C RECIBIDO] Sev={event.Severity} | Src={event.SourceName} | "
            f"Cond={cond} | Active={active} | Acked={acked} | Retain={retain} | {msg}"
        )


async def connect_mw(username: str, password: str) -> Client:
    client = Client(url=MW_URL, timeout=5.0)
    client.set_user(username)
    client.set_password(password)
    await client.set_security(
        SecurityPolicyBasic256Sha256,
        certificate=os.path.join(REPO_ROOT, "pki/own/certs/client_cert.der"),
        private_key=os.path.join(REPO_ROOT, "pki/own/private/client_key.pem"),
        server_certificate=os.path.join(REPO_ROOT, "pki/own/certs/server_cert.der"),
    )
    await client.connect()
    return client


async def run_test() -> None:
    if os.path.exists(CSV_PATH):
        os.remove(CSV_PATH)

    print("1) Lanzando servidores PLC (4841), Cinta (4842) y Middleware (4850)...")
    plc_proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "servers/plc_linea.py",
        cwd=REPO_ROOT,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    cinta_proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "servers/cinta_sensores.py",
        cwd=REPO_ROOT,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    mw_proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "middleware/middleware_supervision.py",
        cwd=REPO_ROOT,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    try:
        # Esperar a que los 3 servidores estén listos
        await asyncio.sleep(5.0)

        print("2) Conectando cliente OPC UA al Middleware (4850) como supervisor...")
        client = await connect_mw("supervisor", "sup1234")
        try:
            idx = await client.get_namespace_index(NS_URI)
            idx_packml = await client.get_namespace_index(PACKML_NS)
            idx_di = await client.get_namespace_index(DI_NS)
            idx_rob = await client.get_namespace_index(ROBOTICS_NS)

            sup = await client.nodes.objects.get_child([f"{idx}:Supervision1"])
            cinta = await client.nodes.objects.get_child([f"{idx}:Cinta1"])
            linea = await client.nodes.objects.get_child([f"{idx}:Linea1"])
            robot = await client.nodes.objects.get_child([f"{idx}:Robot1"])

            # Nodos Supervision1
            n_estado = await sup.get_child([f"{idx}:EstadoGlobalProduccion"])
            n_cajas_h = await sup.get_child([f"{idx}:RendimientoCajasHora"])
            n_pales_h = await sup.get_child([f"{idx}:RendimientoPalesHora"])
            n_efic = await sup.get_child([f"{idx}:EficienciaLinea"])
            n_alerta = await sup.get_child([f"{idx}:AlertaActiva"])
            n_causa = await sup.get_child([f"{idx}:CausaAlerta"])
            n_hora = await sup.get_child([f"{idx}:HoraSimulada"])
            n_accion = await sup.get_child([f"{idx}:UltimaAccionControl"])
            n_c_plc = await sup.get_child([f"{idx}:ConexionPLC"])
            n_c_cinta = await sup.get_child([f"{idx}:ConexionCinta"])

            # Nodos estándar Companion Specs en Linea1, Cinta1 y Robot1
            n_packml_state = await linea.get_child([f"{idx_packml}:CurrentState"])
            n_prod_count = await linea.get_child([f"{idx_packml}:ProdProcessedCount"])
            n_stop_reason = await linea.get_child([f"{idx_packml}:StopReason"])
            n_plc_health = await linea.get_child([f"{idx_di}:DeviceHealth"])

            n_vel = await cinta.get_child([f"{idx}:VelocidadActual"])
            n_acum = await cinta.get_child([f"{idx}:NivelAcumulacion"])
            n_cinta_health = await cinta.get_child([f"{idx_di}:DeviceHealth"])

            n_actual_pos = await robot.get_child([f"{idx_rob}:ActualPosition"])
            n_motion_cat = await robot.get_child([f"{idx_rob}:MotionDeviceCategory"])
            n_in_control = await robot.get_child([f"{idx_rob}:InControl"])

            # Verificar lectura de Companion Specs de Robot1
            pos = await n_actual_pos.read_value()
            cat = await n_motion_cat.read_value()
            ctrl = await n_in_control.read_value()
            assert isinstance(pos, list) and len(pos) == 6, f"ActualPosition inválido: {pos}"
            assert cat == "Articulated", f"MotionDeviceCategory inesperado: {cat}"
            assert isinstance(ctrl, bool), f"InControl inesperado: {ctrl}"

            # Suscribirse a eventos Alarms & Conditions (OffNormalAlarmType) en Supervision1
            collector = EventCollector()
            sub = await client.create_subscription(250, collector)
            alarm_type = client.get_node(ua.ObjectIds.OffNormalAlarmType)
            await sub.subscribe_events(sup, alarm_type)

            # Esperar a que PLC y Cinta estén conectados
            for _ in range(15):
                if await n_c_plc.read_value() and await n_c_cinta.read_value():
                    break
                await asyncio.sleep(0.5)

            assert await n_c_plc.read_value() is True, "Middleware no conectó al PLC"
            assert await n_c_cinta.read_value() is True, "Middleware no conectó a la Cinta"
            await asyncio.sleep(1.5)

            estado_nom = await n_estado.read_value()
            cajas_h = await n_cajas_h.read_value()
            pales_h = await n_pales_h.read_value()
            efic = await n_efic.read_value()
            hora = await n_hora.read_value()
            packml_nom = _text(await n_packml_state.read_value())
            plc_health = await n_plc_health.read_value()
            cinta_health = await n_cinta_health.read_value()
            print(
                f"  [NOMINAL] Estado={estado_nom} | PackML={packml_nom} | "
                f"Salud[PLC={plc_health},Cinta={cinta_health}] | "
                f"Cajas/h={cajas_h} | Pales/h={pales_h} | Eficiencia={efic}% | HoraSim={hora}"
            )
            assert estado_nom == "OPTIMAL", f"Se esperaba OPTIMAL, se obtuvo {estado_nom}"
            assert packml_nom == "Execute", f"Se esperaba PackML Execute, se obtuvo {packml_nom}"
            assert plc_health == "NORMAL", f"Se esperaba DeviceHealth PLC NORMAL, se obtuvo {plc_health}"
            assert cinta_health == "NORMAL", f"Se esperaba DeviceHealth Cinta NORMAL, se obtuvo {cinta_health}"
            assert cajas_h > 0, "RendimientoCajasHora debería ser > 0"
            assert efic > 0, "EficienciaLinea debería ser > 0"
            assert len(hora) > 0, "HoraSimulada vacía"

            print("3) Inyectando ATASCO ('a') en cinta_sensores.py para probar detección, A&C y control...")
            assert cinta_proc.stdin is not None
            cinta_proc.stdin.write(b"a\n")
            await cinta_proc.stdin.drain()

            saw_degraded = False
            saw_speed_reduced = False
            saw_stopped_by_mw = False

            for i in range(25):
                await asyncio.sleep(1.0)
                est = await n_estado.read_value()
                acum = await n_acum.read_value()
                vel = await n_vel.read_value()
                packml_st = _text(await n_packml_state.read_value())
                stop_rsn = await n_stop_reason.read_value()
                accion = await n_accion.read_value()
                alerta = await n_alerta.read_value()
                print(
                    f"  t+{i+1:02d}s | Global={est:10s} | Alerta={str(alerta):5s} | "
                    f"Acum={acum:5.1f}% | Vel={vel:.2f} | PackML={packml_st:7s} | Accion={accion}"
                )
                if est == "DEGRADED":
                    saw_degraded = True
                if vel <= 0.55:
                    saw_speed_reduced = True
                if packml_st == "Stopped" and "PararLinea" in accion:
                    saw_stopped_by_mw = True
                    assert len(stop_rsn) > 0, "PackML StopReason debería indicar el motivo de parada"
                    break

            assert saw_degraded, "No se detectó estado DEGRADED al superar 75% de acumulación"
            assert saw_speed_reduced, "El middleware no redujo VelocidadActual mediante AjustarVelocidad()"
            assert saw_stopped_by_mw, "El middleware no invocó PararLinea() tras saturación crítica (>90% >5s)"
            assert len(collector.events) >= 1, "No se recibieron eventos A&C OffNormalAlarmType"

            # Verificar campos estándar A&C en los eventos recibidos
            first_ev = collector.events[-1]
            assert _text(getattr(first_ev, "ActiveState", "")) in ("Active", "Inactive")
            assert _text(getattr(first_ev, "AckedState", "")) in ("Acknowledged", "Unacknowledged")
            assert hasattr(first_ev, "Retain")

            print("4) Verificando Histórico nativo OPC UA (read_raw_history y read_event_history)...")
            ahora = datetime.now(timezone.utc) + timedelta(seconds=5)
            desde = ahora - timedelta(minutes=10)

            for nombre, nodo in [
                ("RendimientoCajasHora", n_cajas_h),
                ("VelocidadActual", n_vel),
                ("NivelAcumulacion", n_acum),
                ("ProdProcessedCount", n_prod_count),
            ]:
                hist_vals = await nodo.read_raw_history(
                    starttime=desde,
                    endtime=ahora,
                    numvalues=200,
                    return_bounds=False,
                )
                print(f"  [HISTORY DATA] {nombre}: {len(hist_vals)} muestras")
                assert len(hist_vals) >= 1, f"Sin muestras en histórico OPC UA para {nombre}"

            hist_events = await sup.read_event_history(
                starttime=desde,
                endtime=ahora,
                numvalues=200,
                evtypes=ua.ObjectIds.OffNormalAlarmType,
            )
            print(f"  [HISTORY EVENTS] Supervision1 OffNormalAlarmType: {len(hist_events)} eventos")
            assert len(hist_events) >= 1, "Sin eventos A&C en read_event_history() de Supervision1"

            await sub.delete()
        finally:
            await client.disconnect()

        print("5) Verificando histórico CSV generado...")
        assert os.path.exists(CSV_PATH), f"No se encontró {CSV_PATH}"
        with open(CSV_PATH, "r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        print(f"  [CSV] {len(rows)} muestras registradas en {CSV_PATH}")
        assert len(rows) >= 5, "El CSV tiene muy pocas muestras"

        print("\n✅ TODAS LAS PRUEBAS DEL MIDDLEWARE (T3.0b: Companion Specs + A&C + HistoryRead) PASARON.")
    finally:
        for proc in (mw_proc, cinta_proc, plc_proc):
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    proc.kill()


if __name__ == "__main__":
    asyncio.run(run_test())
