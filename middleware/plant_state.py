"""Estado compartido de planta, reloj simulado, helpers ua.Variant e histórico CSV."""

from __future__ import annotations

import csv
import os
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Tuple

from asyncua import ua


# ---------------------------------------------------------------------------
# Helpers de tipado estricto para evitar BadTypeMismatch en asyncua
# ---------------------------------------------------------------------------

def v_uint16(value: int) -> ua.Variant:
    return ua.Variant(max(0, int(value)), ua.VariantType.UInt16)


def v_uint32(value: int) -> ua.Variant:
    return ua.Variant(max(0, int(value)), ua.VariantType.UInt32)


def v_double(value: float) -> ua.Variant:
    return ua.Variant(float(value), ua.VariantType.Double)


def v_double_array(values: List[float], length: int = 6) -> ua.Variant:
    arr = [float(x) for x in (values or [])][:length]
    while len(arr) < length:
        arr.append(0.0)
    return ua.Variant(arr, ua.VariantType.Double)


def v_bool(value: bool) -> ua.Variant:
    return ua.Variant(bool(value), ua.VariantType.Boolean)


def v_str(value: Any) -> ua.Variant:
    return ua.Variant("" if value is None else str(value), ua.VariantType.String)


def v_localized_text(value: Any) -> ua.LocalizedText:
    if isinstance(value, ua.LocalizedText):
        return value
    return ua.LocalizedText("" if value is None else str(value))


# ---------------------------------------------------------------------------
# Reloj simulado sincronizado
# ---------------------------------------------------------------------------

class SimClock:
    """Mantiene una hora simulada sincronizada con escala configurable."""

    def __init__(self, time_scale: float = 1.0) -> None:
        self.time_scale = max(0.1, float(time_scale))
        self._start_mono = time.monotonic()
        self._start_wall = datetime.now(timezone.utc)

    def elapsed_sim_seconds(self) -> float:
        return (time.monotonic() - self._start_mono) * self.time_scale

    def now(self) -> datetime:
        return self._start_wall + timedelta(seconds=self.elapsed_sim_seconds())

    def isoformat(self) -> str:
        return self.now().strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------------
# Estado consolidado de planta (Companion Specs: PackML, DI, Machinery, Robotics)
# ---------------------------------------------------------------------------

@dataclass
class PlantState:
    # Conexiones
    plc_connected: bool = False
    cinta_connected: bool = False
    robot_connected: bool = False

    # PLC (Linea1 — PackML + DI + proyecto)
    current_state: str = "Stopped"  # Execute | Held | Stopped | Aborted
    prod_processed_count: int = 0
    stop_reason: str = ""
    pale_disponible: bool = True
    tipo_caja_lote: str = "Caja_Tipo_A"
    plc_device_health: str = "NORMAL"  # NORMAL | CHECK_FUNCTION | FAILURE

    # Cinta (Cinta1 — DI + proyecto)
    velocidad_actual: float = 0.0
    estado_marcha: bool = False
    nivel_acumulacion: float = 0.0
    cinta_device_health: str = "NORMAL"  # NORMAL | CHECK_FUNCTION | FAILURE

    # Robot (Robot1 — Robotics + DI + proyecto)
    estado_robot: str = "WAITING_BOX"
    cajas_paletizadas: int = 0
    cajas_en_pale_actual: int = 0
    capa_actual: int = 1
    progreso_pale: float = 0.0
    tiempo_ciclo_caja: float = 0.0
    actual_position: List[float] = field(default_factory=lambda: [0.0] * 6)
    motion_device_category: str = "Articulated"
    in_control: bool = True
    robot_device_health: str = "NORMAL"
    patron_activo: str = "Patron_A"

    # Alarmas A&C (OffNormalAlarmType) activas recibidas de servidores fuente
    # Clave: (source_name, condition_name) -> metadatos del evento
    source_alarms: Dict[Tuple[str, str], Dict[str, Any]] = field(default_factory=dict)

    # Supervisión (Supervision1)
    estado_global: str = "STOPPED"
    rendimiento_cajas_hora: float = 0.0
    rendimiento_pales_hora: float = 0.0
    eficiencia_linea: float = 0.0
    alerta_activa: bool = False
    nivel_alerta: str = "NONE"  # NONE | WARNING | CRITICAL
    causa_alerta: str = "Sin alertas"
    hora_simulada: str = ""
    ultima_accion_control: str = "Ninguna"

    def snapshot_dict(self) -> Dict[str, Any]:
        return {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
            "hora_simulada": self.hora_simulada,
            "estado_global": self.estado_global,
            "alerta_activa": self.alerta_activa,
            "nivel_alerta": self.nivel_alerta,
            "causa_alerta": self.causa_alerta,
            "rendimiento_cajas_hora": round(self.rendimiento_cajas_hora, 2),
            "rendimiento_pales_hora": round(self.rendimiento_pales_hora, 2),
            "eficiencia_linea": round(self.eficiencia_linea, 2),
            "current_state": self.current_state,
            "prod_processed_count": self.prod_processed_count,
            "stop_reason": self.stop_reason,
            "pale_disponible": self.pale_disponible,
            "tipo_caja_lote": self.tipo_caja_lote,
            "plc_device_health": self.plc_device_health,
            "velocidad_actual": round(self.velocidad_actual, 3),
            "estado_marcha": self.estado_marcha,
            "nivel_acumulacion": round(self.nivel_acumulacion, 2),
            "cinta_device_health": self.cinta_device_health,
            "estado_robot": self.estado_robot,
            "cajas_paletizadas": self.cajas_paletizadas,
            "cajas_en_pale_actual": self.cajas_en_pale_actual,
            "capa_actual": self.capa_actual,
            "progreso_pale": round(self.progreso_pale, 2),
            "patron_activo": self.patron_activo,
            "robot_device_health": self.robot_device_health,
            "ultima_accion_control": self.ultima_accion_control,
            "plc_connected": self.plc_connected,
            "cinta_connected": self.cinta_connected,
            "robot_connected": self.robot_connected,
        }


# ---------------------------------------------------------------------------
# Registro histórico (buffer en memoria + CSV)
# ---------------------------------------------------------------------------

CSV_FIELDS = [
    "timestamp_utc",
    "hora_simulada",
    "estado_global",
    "alerta_activa",
    "nivel_alerta",
    "causa_alerta",
    "rendimiento_cajas_hora",
    "rendimiento_pales_hora",
    "eficiencia_linea",
    "current_state",
    "prod_processed_count",
    "stop_reason",
    "pale_disponible",
    "tipo_caja_lote",
    "plc_device_health",
    "velocidad_actual",
    "estado_marcha",
    "nivel_acumulacion",
    "cinta_device_health",
    "estado_robot",
    "cajas_paletizadas",
    "cajas_en_pale_actual",
    "capa_actual",
    "progreso_pale",
    "patron_activo",
    "robot_device_health",
    "ultima_accion_control",
    "plc_connected",
    "cinta_connected",
    "robot_connected",
]


class HistoryLogger:
    """Mantiene un buffer circular en memoria y vuelca cada muestra a CSV."""

    def __init__(self, csv_path: str, max_samples: int = 1000) -> None:
        self.csv_path = csv_path
        self.buffer: Deque[Dict[str, Any]] = deque(maxlen=max_samples)
        os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
        write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
        if write_header:
            with open(self.csv_path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
                writer.writeheader()

    def record(self, state: PlantState) -> Dict[str, Any]:
        row = state.snapshot_dict()
        self.buffer.append(row)
        with open(self.csv_path, "a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            writer.writerow(row)
        return row
