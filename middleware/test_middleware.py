"""Prueba de integración extremo a extremo del Middleware OPC UA (T2.7–T2.9).

Valida en vivo contra servers/plc_linea.py (4841) y servers/cinta_sensores.py (4842):
1. Arranque del servidor 4850 con modelo XML, seguridad Basic256Sha256 y RBAC.
2. Conexión del middleware a PLC y Cinta + suscripciones DataChange + KPIs nominales.
3. Inyección de atasco en Cinta -> detección DEGRADED/BOTTLENECK + control bidireccional
   (AjustarVelocidad y PararLinea) + recepción de Eventos/Alarmas nativas OPC UA.
4. Generación del histórico CSV en middleware/historico_produccion.csv.
"""

from __future__ import annotations

import asyncio
import csv
import os
import sys

from asyncua import Client
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MW_URL = "opc.tcp://localhost:4850/middleware/supervision"
NS_URI = "http://upv.es/paletizacion"
CSV_PATH = os.path.join(REPO_ROOT, "middleware", "historico_produccion.csv")


class EventCollector:
    def __init__(self) -> None:
        self.events = []

    def event_notification(self, event) -> None:
        self.events.append(event)
        msg = event.Message.Text if hasattr(event.Message, "Text") else str(event.Message)
        print(f"  [EVENTO RECIBIDO] Severity={event.Severity} | Source={event.SourceName} | {msg}")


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
            sup = await client.nodes.objects.get_child([f"{idx}:Supervision1"])
            cinta = await client.nodes.objects.get_child([f"{idx}:Cinta1"])
            linea = await client.nodes.objects.get_child([f"{idx}:Linea1"])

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
            n_vel = await cinta.get_child([f"{idx}:VelocidadActual"])
            n_acum = await cinta.get_child([f"{idx}:NivelAcumulacion"])
            n_est_lin = await linea.get_child([f"{idx}:EstadoLinea"])

            # Suscribirse a eventos nativos OPC UA en Supervision1
            collector = EventCollector()
            sub = await client.create_subscription(250, collector)
            await sub.subscribe_events(sup)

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
            print(
                f"  [NOMINAL] Estado={estado_nom} | Cajas/h={cajas_h} | Pales/h={pales_h} | "
                f"Eficiencia={efic}% | HoraSim={hora}"
            )
            assert estado_nom == "OPTIMAL", f"Se esperaba OPTIMAL, se obtuvo {estado_nom}"
            assert cajas_h > 0, "RendimientoCajasHora debería ser > 0"
            assert efic > 0, "EficienciaLinea debería ser > 0"
            assert len(hora) > 0, "HoraSimulada vacía"

            print("3) Inyectando ATASCO ('a') en cinta_sensores.py para probar detección y control...")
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
                est_lin = await n_est_lin.read_value()
                accion = await n_accion.read_value()
                causa = await n_causa.read_value()
                alerta = await n_alerta.read_value()
                print(
                    f"  t+{i+1:02d}s | Global={est:10s} | Alerta={str(alerta):5s} | "
                    f"Acum={acum:5.1f}% | Vel={vel:.2f} | Linea={est_lin:7s} | Accion={accion}"
                )
                if est == "DEGRADED":
                    saw_degraded = True
                if vel <= 0.55:
                    saw_speed_reduced = True
                if est_lin == "STOPPED" and "PararLinea" in accion:
                    saw_stopped_by_mw = True
                    break

            assert saw_degraded, "No se detectó estado DEGRADED al superar 75% de acumulación"
            assert saw_speed_reduced, "El middleware no redujo VelocidadActual mediante AjustarVelocidad()"
            assert saw_stopped_by_mw, "El middleware no invocó PararLinea() tras saturación crítica (>90% >5s)"
            assert len(collector.events) >= 1, "No se recibieron eventos/alarmas nativas OPC UA"

            await sub.delete()
        finally:
            await client.disconnect()

        print("4) Verificando histórico CSV generado...")
        assert os.path.exists(CSV_PATH), f"No se encontró {CSV_PATH}"
        with open(CSV_PATH, "r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        print(f"  [CSV] {len(rows)} muestras registradas en {CSV_PATH}")
        assert len(rows) >= 5, "El CSV tiene muy pocas muestras"

        print("\n✅ TODAS LAS PRUEBAS DEL MIDDLEWARE (T2.7–T2.9) PASARON CORRECTAMENTE.")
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
