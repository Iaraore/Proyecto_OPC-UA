"""T2.8 / T3.0b: Cálculo de KPIs, detección temporal de cuellos de botella y control bidireccional."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Optional, Tuple

from opcua_clients import SourceClientManager
from plant_state import PlantState, SimClock

logger = logging.getLogger("middleware.analytics")


LOTE_A_PATRON = {
    "Caja_Tipo_A": "Patron_A",
    "Caja_Tipo_B": "Patron_B",
}


@dataclass
class AlertTransition:
    """Representa una transición de alarma para emitir un evento Alarms & Conditions (Part 9)."""

    severity: int  # 100=INFO/NORMAL, 500=WARNING/DEGRADED, 900=CRITICAL/BOTTLENECK|STOPPED
    source_name: str
    condition_name: str
    message: str
    estado_global: str
    nivel_alerta: str
    active: bool


class AnalyticsAndControlEngine:
    """Calcula KPIs, evalúa reglas de correlación temporal y ejecuta control bidireccional."""

    def __init__(
        self,
        config: Dict[str, Any],
        state: PlantState,
        clock: SimClock,
        clients: SourceClientManager,
    ) -> None:
        self.state = state
        self.clock = clock
        self.clients = clients

        sim = config["simulation"]
        thr = config["thresholds"]

        self.cajas_por_pale = max(1, int(sim.get("cajas_por_pale", 12)))
        self.nominal_cajas_hora = max(1.0, float(sim.get("nominal_cajas_hora", 360.0)))

        self.starvation_warn_sec = float(thr.get("starvation_warn_sec", 10.0))
        self.starvation_crit_sec = float(thr.get("starvation_crit_sec", 20.0))
        self.blocking_warn_pct = float(thr.get("blocking_warn_pct", 75.0))
        self.blocking_crit_pct = float(thr.get("blocking_crit_pct", 90.0))
        self.blocking_crit_sec = float(thr.get("blocking_crit_sec", 5.0))
        self.control_cooldown_sec = float(thr.get("control_cooldown_sec", 6.0))

        # Temporizadores de correlación temporal
        self._starvation_since: Optional[float] = None
        self._blocking_crit_since: Optional[float] = None

        # Ventana deslizante para KPIs (sim_sec, cajas, pales)
        self._samples: Deque[Tuple[float, int, int]] = deque(maxlen=120)

        # Estado de control bidireccional
        self._last_speed_cmd_ts: float = 0.0
        self._last_stop_cmd_ts: float = 0.0
        self._last_lote_seen: Optional[str] = None
        self._speed_overridden_by_mw: bool = False

        # Último estado de alerta emitido (para evitar spam de eventos A&C)
        self._last_alert_key: Tuple[str, str, str, str] = ("", "", "", "")
        self._active_condition_name: str = "SupervisionPlanta"

    async def step(self) -> Optional[AlertTransition]:
        """Ejecuta un ciclo de análisis, KPIs, detección de alertas y control."""
        now_mono = time.monotonic()
        sim_sec = self.clock.elapsed_sim_seconds()
        self.state.hora_simulada = self.clock.isoformat()

        # 1) Reglas de correlación temporal y estado global
        estado_global, alerta_activa, nivel_alerta, causa, source_name, cond_name = (
            self._evaluate_rules(now_mono)
        )

        self.state.estado_global = estado_global
        self.state.alerta_activa = alerta_activa
        self.state.nivel_alerta = nivel_alerta
        self.state.causa_alerta = causa

        # 2) Cálculo continuo de KPIs
        self._compute_kpis(sim_sec)

        # 3) Control bidireccional automático
        await self._execute_control(now_mono, estado_global, causa)

        # 4) Detectar transición de alerta para evento OPC UA Alarms & Conditions
        alert_key = (estado_global, nivel_alerta, source_name, cond_name)
        if alert_key != self._last_alert_key:
            prev_cond = self._active_condition_name
            self._last_alert_key = alert_key

            if alerta_activa:
                self._active_condition_name = cond_name
                severity = 500 if nivel_alerta == "WARNING" else 900
                return AlertTransition(
                    severity=severity,
                    source_name=source_name,
                    condition_name=cond_name,
                    message=f"[{estado_global}] {causa}",
                    estado_global=estado_global,
                    nivel_alerta=nivel_alerta,
                    active=True,
                )

            # Transición a estado nominal (desactivación de condición A&C)
            return AlertTransition(
                severity=100,
                source_name=source_name,
                condition_name=prev_cond,
                message=f"[{estado_global}] {causa}",
                estado_global=estado_global,
                nivel_alerta=nivel_alerta,
                active=False,
            )
        return None

    def _active_source_alarm(self, source_prefix: str) -> Optional[Dict[str, Any]]:
        """Devuelve la alarma A&C activa de mayor severidad recibida de un origen."""
        matches = [
            ev
            for (src, _), ev in self.state.source_alarms.items()
            if src == source_prefix and ev.get("active", False)
        ]
        if not matches:
            return None
        return max(matches, key=lambda e: int(e.get("severity", 0)))

    def _evaluate_rules(self, now_mono: float) -> Tuple[str, bool, str, str, str, str]:
        st = self.state

        # Seguimiento temporal de Starvation (solo si el robot está conectado y PackML == Execute)
        starvation_dur = 0.0
        if st.robot_connected and st.estado_robot == "WAITING_BOX" and st.current_state == "Execute":
            if self._starvation_since is None:
                self._starvation_since = now_mono
            starvation_dur = now_mono - self._starvation_since
        else:
            self._starvation_since = None

        # Seguimiento temporal de Blocking crítico (>= 90% durante > 5 s)
        blocking_crit_dur = 0.0
        if st.cinta_connected and st.nivel_acumulacion >= self.blocking_crit_pct:
            if self._blocking_crit_since is None:
                self._blocking_crit_since = now_mono
            blocking_crit_dur = now_mono - self._blocking_crit_since
        else:
            self._blocking_crit_since = None

        # --- Prioridad 1: Fallo o parada de línea (STOPPED / CRITICAL) ---
        plc_alarm = self._active_source_alarm("Linea1")
        if st.plc_connected and (
            st.current_state in ("Stopped", "Aborted")
            or st.plc_device_health == "FAILURE"
            or (plc_alarm is not None and plc_alarm.get("severity", 0) >= 500)
        ):
            detalle = (
                st.stop_reason
                or (plc_alarm["message"] if plc_alarm and plc_alarm.get("message") else "")
                or f"PackML CurrentState={st.current_state} (DeviceHealth={st.plc_device_health})"
            )
            cond = (
                plc_alarm["condition_name"]
                if plc_alarm and plc_alarm.get("condition_name")
                else ("ParadaEmergencia" if st.current_state == "Aborted" else "ParadaLinea")
            )
            return ("STOPPED", True, "CRITICAL", f"Parada/Alarma de línea: {detalle}", "Linea1", cond)

        robot_alarm = self._active_source_alarm("Robot1")
        if st.robot_connected and (
            st.estado_robot == "ERROR"
            or st.robot_device_health == "FAILURE"
            or (robot_alarm is not None and robot_alarm.get("severity", 0) >= 900)
        ):
            detalle = (
                robot_alarm["message"]
                if robot_alarm and robot_alarm.get("message")
                else f"Fallo crítico en robot (EstadoRobot={st.estado_robot}, DeviceHealth={st.robot_device_health})"
            )
            return ("STOPPED", True, "CRITICAL", detalle, "Robot1", "FalloRobot")

        if st.plc_connected and st.current_state == "Held":
            return (
                "STOPPED",
                True,
                "WARNING",
                "Línea pausada (PackML CurrentState=Held)",
                "Linea1",
                "LineaPausada",
            )

        if not st.plc_connected and not st.cinta_connected and not st.robot_connected:
            return (
                "STOPPED",
                True,
                "CRITICAL",
                "Sin conexión con servidores fuente OPC UA",
                "Middleware",
                "SinConexionFuentes",
            )

        # --- Prioridad 2: Cuellos de botella críticos (BOTTLENECK / CRITICAL) ---
        if st.cinta_connected and blocking_crit_dur > self.blocking_crit_sec:
            return (
                "BOTTLENECK",
                True,
                "CRITICAL",
                f"Saturación crítica en cinta (Blocking): {st.nivel_acumulacion:.1f}% durante {blocking_crit_dur:.1f}s",
                "Cinta1",
                "SaturacionCinta",
            )

        if st.robot_connected and starvation_dur > self.starvation_crit_sec:
            return (
                "BOTTLENECK",
                True,
                "CRITICAL",
                f"Inanición crítica del robot (Starvation): WAITING_BOX durante {starvation_dur:.1f}s",
                "Robot1",
                "InanicionRobot",
            )

        # --- Prioridad 3: Avisos de degradación (DEGRADED / WARNING) ---
        if st.cinta_connected and st.nivel_acumulacion >= self.blocking_warn_pct:
            return (
                "DEGRADED",
                True,
                "WARNING",
                f"Aviso de saturación en cinta (Blocking): {st.nivel_acumulacion:.1f}%",
                "Cinta1",
                "SaturacionCinta",
            )

        if st.robot_connected and starvation_dur > self.starvation_warn_sec:
            return (
                "DEGRADED",
                True,
                "WARNING",
                f"Aviso de inanición del robot (Starvation): WAITING_BOX durante {starvation_dur:.1f}s",
                "Robot1",
                "InanicionRobot",
            )

        cinta_alarm = self._active_source_alarm("Cinta1")
        if st.cinta_connected and (
            st.cinta_device_health == "FAILURE"
            or (cinta_alarm is not None and cinta_alarm.get("severity", 0) >= 500)
        ):
            cond = cinta_alarm["condition_name"] if cinta_alarm else "FalloCinta"
            msg = (
                cinta_alarm["message"]
                if cinta_alarm and cinta_alarm.get("message")
                else f"Anomalía en cinta (DeviceHealth={st.cinta_device_health})"
            )
            return ("DEGRADED", True, "WARNING", msg, "Cinta1", cond)

        if st.cinta_connected and not st.estado_marcha:
            return (
                "DEGRADED",
                True,
                "WARNING",
                "Cinta detenida (EstadoMarcha=False) con línea activa",
                "Cinta1",
                "CintaDetenida",
            )

        # --- Operación nominal (OPTIMAL / NONE) ---
        return ("OPTIMAL", False, "NONE", "Operación nominal sin alertas", "Supervision1", "Normal")

    def _compute_kpis(self, sim_sec: float) -> None:
        st = self.state
        self._samples.append((sim_sec, st.cajas_paletizadas, st.prod_processed_count))

        if st.estado_global == "STOPPED":
            st.rendimiento_cajas_hora = 0.0
            st.rendimiento_pales_hora = 0.0
            st.eficiencia_linea = 0.0
            return

        cajas_hora = 0.0
        pales_hora = 0.0

        # 1) Si hay datos reales del robot, usar ventana deslizante o TiempoCicloCaja
        if st.robot_connected:
            t0, c0, p0 = self._samples[0]
            dt = sim_sec - t0
            dc = st.cajas_paletizadas - c0
            dp = st.prod_processed_count - p0
            if dt >= 5.0 and dc > 0:
                cajas_hora = (dc / dt) * 3600.0
            elif st.tiempo_ciclo_caja > 0.1 and st.estado_robot in ("PICKING", "PLACING"):
                cajas_hora = 3600.0 / st.tiempo_ciclo_caja

            if dt >= 5.0 and dp > 0:
                pales_hora = (dp / dt) * 3600.0
            else:
                pales_hora = cajas_hora / self.cajas_por_pale

        # 2) Si el robot no está conectado aún, estimar según velocidad de cinta y marcha
        elif st.cinta_connected and st.estado_marcha:
            factor_vel = max(0.0, min(2.0, st.velocidad_actual / 1.0))
            cajas_hora = self.nominal_cajas_hora * factor_vel
            if st.estado_global == "DEGRADED":
                cajas_hora *= 0.8
            elif st.estado_global == "BOTTLENECK":
                cajas_hora *= 0.45
            pales_hora = cajas_hora / self.cajas_por_pale

        eficiencia = (cajas_hora / self.nominal_cajas_hora) * 100.0
        if st.estado_global == "DEGRADED":
            eficiencia = min(eficiencia, 80.0)
        elif st.estado_global == "BOTTLENECK":
            eficiencia = min(eficiencia, 50.0)

        st.rendimiento_cajas_hora = round(max(0.0, cajas_hora), 2)
        st.rendimiento_pales_hora = round(max(0.0, pales_hora), 2)
        st.eficiencia_linea = round(max(0.0, min(100.0, eficiencia)), 2)

    async def _execute_control(self, now_mono: float, estado_global: str, causa: str) -> None:
        st = self.state

        # 1) Sincronizar cambio de lote PLC -> patrón de robot (CambiarProgramaRobot)
        if st.plc_connected and st.tipo_caja_lote != self._last_lote_seen:
            prev_lote = self._last_lote_seen
            self._last_lote_seen = st.tipo_caja_lote
            if prev_lote is not None and st.robot_connected:
                patron_objetivo = LOTE_A_PATRON.get(st.tipo_caja_lote, "Patron_A")
                if st.patron_activo != patron_objetivo:
                    ok, msg = await self.clients.cambiar_programa_robot(patron_objetivo)
                    if ok:
                        st.ultima_accion_control = msg

        # 1b) Si el PLC está parado/abortado/pausado, frenar la cinta al mínimo automáticamente
        if (
            estado_global == "STOPPED"
            and st.plc_connected
            and st.current_state in ("Stopped", "Aborted", "Held")
            and st.cinta_connected
            and st.velocidad_actual > 0.15
            and now_mono - self._last_speed_cmd_ts >= self.control_cooldown_sec
        ):
            ok, msg = await self.clients.ajustar_velocidad(0.1)
            if ok:
                self._last_speed_cmd_ts = now_mono
                self._speed_overridden_by_mw = True
                st.ultima_accion_control = f"Parada PLC -> {msg}"

        # 2) Control ante Blocking (saturación en cinta)
        if st.cinta_connected and "Blocking" in causa:
            if estado_global == "BOTTLENECK":
                if now_mono - self._last_speed_cmd_ts >= self.control_cooldown_sec:
                    if st.velocidad_actual > 0.25:
                        ok, msg = await self.clients.ajustar_velocidad(0.2)
                        if ok:
                            self._last_speed_cmd_ts = now_mono
                            self._speed_overridden_by_mw = True
                            st.ultima_accion_control = msg
                if (
                    st.plc_connected
                    and st.current_state == "Execute"
                    and now_mono - self._last_stop_cmd_ts >= self.control_cooldown_sec * 2
                ):
                    ok, msg = await self.clients.parar_linea(
                        "Saturación crítica en cinta (>=90% >5s)", False
                    )
                    if ok:
                        self._last_stop_cmd_ts = now_mono
                        st.ultima_accion_control = msg
            elif estado_global == "DEGRADED":
                if (
                    st.velocidad_actual > 0.6
                    and now_mono - self._last_speed_cmd_ts >= self.control_cooldown_sec
                ):
                    ok, msg = await self.clients.ajustar_velocidad(0.5)
                    if ok:
                        self._last_speed_cmd_ts = now_mono
                        self._speed_overridden_by_mw = True
                        st.ultima_accion_control = msg

        # 3) Control ante Starvation (inanición del robot)
        elif st.cinta_connected and "Starvation" in causa:
            target_vel = 1.8 if estado_global == "BOTTLENECK" else 1.5
            if (
                st.velocidad_actual < target_vel - 0.1
                and now_mono - self._last_speed_cmd_ts >= self.control_cooldown_sec
            ):
                ok, msg = await self.clients.ajustar_velocidad(target_vel)
                if ok:
                    self._last_speed_cmd_ts = now_mono
                    self._speed_overridden_by_mw = True
                    st.ultima_accion_control = msg

        # 4) Recuperación automática a velocidad nominal cuando vuelve a OPTIMAL
        elif (
            estado_global == "OPTIMAL"
            and self._speed_overridden_by_mw
            and st.cinta_connected
            and st.estado_marcha
            and st.nivel_acumulacion < 50.0
            and abs(st.velocidad_actual - 1.0) > 0.15
            and now_mono - self._last_speed_cmd_ts >= self.control_cooldown_sec
        ):
            ok, msg = await self.clients.ajustar_velocidad(1.0)
            if ok:
                self._last_speed_cmd_ts = now_mono
                self._speed_overridden_by_mw = False
                st.ultima_accion_control = f"Recuperación nominal: {msg}"
