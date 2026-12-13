from datetime import datetime, timezone
from asyncua import ua
from asyncua.server.history import HistoryDict


class MultiNodeHistoryDict(HistoryDict):
    """Almacena eventos A&C tanto en el nodo Server (emitting_node) como en SourceNode."""

    async def save_event(self, event) -> None:
        if event.emitting_node in self._events_periods:
            await super().save_event(event)
        src_id = getattr(event, "SourceNode", None)
        if src_id is not None and src_id != event.emitting_node and src_id in self._events_periods:
            evts = self._events.setdefault(src_id, [])
            evts.append(event)
            period, count = self._events_periods[src_id]
            now = datetime.now(timezone.utc)
            if period:
                while len(evts) and now - evts[0].Time > period:
                    evts.pop(0)
            if count and len(evts) > count:
                evts.pop(0)


def configurar_storage_historico(server, db_path: str = ""):
    """Configura MultiNodeHistoryDict (soporte completo de datos y eventos Alarms & Conditions)."""
    server.iserver.history_manager.set_storage(MultiNodeHistoryDict())

async def crear_emisor_alarma_ac(server, source_node):

    await source_node.set_event_notifier([
    ua.EventNotifier.SubscribeToEvents,
    ua.EventNotifier.HistoryRead,
])
    alarm_type = server.get_node(ua.ObjectIds.OffNormalAlarmType)
    evgen = await server.get_event_generator(alarm_type, source_node)
    return evgen

async def emitir_alarma_ac(evgen, source_name: str, condition_name: str,
                        message: str, severity: int, active: bool, acked: bool = False):

    #Emitimos un evento conforme a OPC UA Alarms & Conditions
    now = datetime.now(timezone.utc)
    ev = evgen.event

    ev.SourceName = source_name
    ev.ConditionName = condition_name
    ev.Severity = severity
    ev.Time = now
    ev.ReceiveTime = now
    ev.Retain = bool(active)

    ev.EnabledState = ua.LocalizedText("Enabled")
    ev.ActiveState = ua.LocalizedText("Active" if active else "Inactive")
    ev.AckedState = ua.LocalizedText("Acknowledged" if acked else "Unacknowledged")

    await evgen.trigger(message=message)

async def activar_historico(server, source_node, nodos_datos, count: int = 500):
    """Activa historización de variables y eventos (llamar DENTRO de 'async with server:')."""
    storage = server.iserver.history_manager.storage
    await storage.init()
    for nodo in nodos_datos:
        await server.historize_node_data_change(nodo, period=None, count=count)
    await server.historize_node_event(source_node, period=None, count=count)
    await server.historize_node_event(server.nodes.server, period=None, count=count)
