"""Punto de entrada del Middleware OPC UA de supervisión y control (T2.7–T2.9).

Uso (desde la raíz del repositorio Proyecto_OPC-UA):
    python3 middleware/middleware_supervision.py
    python3 middleware/middleware_supervision.py --config middleware/config.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from typing import Any, Dict

# Asegurar que el directorio middleware/ esté en sys.path al ejecutarse desde la raíz
_MW_DIR = os.path.dirname(os.path.abspath(__file__))
if _MW_DIR not in sys.path:
    sys.path.insert(0, _MW_DIR)

from analytics_control import AnalyticsAndControlEngine  # noqa: E402
from opcua_clients import SourceClientManager  # noqa: E402
from plant_state import HistoryLogger, PlantState, SimClock  # noqa: E402
from supervision_server import SupervisionServer  # noqa: E402


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    # Reducir ruido interno de asyncua salvo en modo verbose
    if not verbose:
        logging.getLogger("asyncua").setLevel(logging.WARNING)


def load_config(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


async def run_middleware(config_path: str) -> None:
    logger = logging.getLogger("middleware.main")
    config = load_config(config_path)

    state = PlantState()
    clock = SimClock(time_scale=config["simulation"].get("time_scale", 1.0))
    history = HistoryLogger(
        csv_path=config["history"]["csv_path"],
        max_samples=int(config["history"].get("memory_max_samples", 1000)),
    )
    clients = SourceClientManager(config, state)
    engine = AnalyticsAndControlEngine(config, state, clock, clients)
    sup_server = SupervisionServer(config, state, clients)

    await sup_server.init()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    loop_interval = float(config["simulation"].get("loop_interval_sec", 1.0))

    async with sup_server.server:
        await sup_server.enable_history()
        clients.start()
        logger.info("Middleware OPC UA activo en %s", config["middleware_server"]["endpoint"])
        logger.info("Histórico CSV escribiéndose en %s", config["history"]["csv_path"])

        tick = 0
        try:
            while not stop_event.is_set():
                transition = await engine.step()
                await sup_server.publish_state()
                history.record(state)

                if transition is not None:
                    await sup_server.emit_alarm(transition)

                tick += 1
                if tick % 5 == 0:
                    logger.info(
                        "Estado=%s | Alerta=%s (%s) | Cajas/h=%.1f | Efic=%.1f%% | "
                        "Acum=%.1f%% | Vel=%.2fm/s | PackML=%s | Conn[PLC=%s,Cinta=%s,Robot=%s]",
                        state.estado_global,
                        state.alerta_activa,
                        state.nivel_alerta,
                        state.rendimiento_cajas_hora,
                        state.eficiencia_linea,
                        state.nivel_acumulacion,
                        state.velocidad_actual,
                        state.current_state,
                        "OK" if state.plc_connected else "OFF",
                        "OK" if state.cinta_connected else "OFF",
                        "OK" if state.robot_connected else "OFF",
                    )

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=loop_interval)
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.info("Deteniendo clientes OPC UA del middleware...")
            await clients.stop()
            logger.info("Middleware detenido correctamente.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Middleware OPC UA de supervisión y control")
    parser.add_argument(
        "--config",
        default="middleware/config.json",
        help="Ruta al archivo de configuración JSON (por defecto: middleware/config.json)",
    )
    parser.add_argument("--verbose", action="store_true", help="Activar logs de depuración")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    try:
        asyncio.run(run_middleware(args.config))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
