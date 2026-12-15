import asyncio
from asyncua import Server, ua, uamethod
from server_seguro import OperadorSoloLecturaRuleset, CustomUserManager
from alarms_history import (
    activar_historico,
    configurar_storage_historico,
    crear_emisor_alarma_ac,
    emitir_alarma_ac,
)


async def main():
    server = Server(user_manager=CustomUserManager())
    await server.init()

    # Almacenamiento SQLite para el Histórico nativo OPC UA
    configurar_storage_historico(server, "servers/history_plc.sqlite")

    server.set_endpoint("opc.tcp://localhost:4841/plc/linea")
    await server.set_application_uri("urn:upv:opcua:server")
    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")
    server.set_security_policy(
        [ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],
        permission_ruleset=OperadorSoloLecturaRuleset(),
    )
    server.set_identity_tokens([ua.UserNameIdentityToken])

    for spec in [
        "models/companion_specs/Opc.Ua.Di.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.IA.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.Machinery.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.Robotics.NodeSet2.xml",
        "models/companion_specs/Opc.Ua.PackML.NodeSet2.xml",
    ]:
        await server.import_xml(spec, strict_mode=False)

    await server.import_xml("models/ProyectoOPCUA/proyectoopcua.xml", strict_mode=False)

    idx = await server.get_namespace_index("http://upv.es/paletizacion")
    idx_di = await server.get_namespace_index("http://opcfoundation.org/UA/DI/")
    idx_mach = await server.get_namespace_index("http://opcfoundation.org/UA/Machinery/")
    idx_packml = await server.get_namespace_index("http://opcfoundation.org/UA/PackML/")

    linea = await server.nodes.objects.get_child([f"{idx}:Linea1"])

    pale_disponible = await linea.get_child([f"{idx}:PaleDisponible"])
    tipo_caja_lote = await linea.get_child([f"{idx}:TipoCajaLote"])

    await pale_disponible.write_value(True)
    await tipo_caja_lote.write_value("Caja_Tipo_A")
    await tipo_caja_lote.set_writable()

    DEVICE_HEALTH_ENUM = {
        "NORMAL": 0,
        "FAILURE": 1,
        "CHECK_FUNCTION": 2,
        "OFF_SPEC": 3,
        "MAINTENANCE_REQUIRED": 4,
    }
    DEVICE_HEALTH_NAMES = {v: k for k, v in DEVICE_HEALTH_ENUM.items()}

    # Nodos estándar Companion Specs (ya definidos en proyectoopcua.xml -> solo get_child)
    device_health = await linea.get_child([f"{idx_di}:DeviceHealth"])
    packml_state = await linea.get_child([f"{idx_packml}:CurrentState"])
    prod_processed_count = await linea.get_child([f"{idx_packml}:ProdProcessedCount"])
    stop_reason = await linea.get_child([f"{idx_packml}:StopReason"])

    await device_health.write_value(ua.Variant(DEVICE_HEALTH_ENUM["NORMAL"], ua.VariantType.Int32))
    await packml_state.write_value(ua.LocalizedText("Execute"))
    await prod_processed_count.write_value(ua.Variant(0, ua.VariantType.UInt32))
    await stop_reason.write_value("")

    evgen = await crear_emisor_alarma_ac(server, linea)

    async def set_estado_packml(nuevo_estado: str, salud: str = "NORMAL", motivo: str = ""):
        await packml_state.write_value(ua.LocalizedText(nuevo_estado))
        await device_health.write_value(ua.Variant(DEVICE_HEALTH_ENUM[salud], ua.VariantType.Int32))
        await stop_reason.write_value(motivo)

    metodo_parar = await linea.get_child([f"{idx}:PararLinea"])

    @uamethod
    async def parar_linea(parent, motivo, parada_emergencia):
        if parada_emergencia:
            await set_estado_packml("Aborted", "FAILURE", str(motivo))
            await emitir_alarma_ac(
                evgen,
                source_name="Linea1",
                condition_name="ParadaEmergencia",
                message=f"Parada de emergencia activada: {motivo}",
                severity=900,
                active=True,
            )
        else:
            await set_estado_packml("Stopped", "CHECK_FUNCTION", str(motivo))
            await emitir_alarma_ac(
                evgen,
                source_name="Linea1",
                condition_name="ParadaLinea",
                message=f"Parada normal de línea: {motivo}",
                severity=500,
                active=True,
            )

        return [
            ua.Variant(True, ua.VariantType.Boolean),
            ua.Variant(f"Línea detenida: {motivo}", ua.VariantType.String),
        ]

    server.link_method(metodo_parar, parar_linea)

    # Método CompletarPale (incrementa PackML:ProdProcessedCount y simula cambio de palé)
    async def reponer_pale():
        await asyncio.sleep(3)
        estado_actual = (await packml_state.read_value()).Text
        if estado_actual == "Execute":
            await pale_disponible.write_value(True)

    @uamethod
    async def completar_pale(parent):
        estado_actual = (await packml_state.read_value()).Text
        total_actual = await prod_processed_count.read_value()

        if estado_actual != "Execute":
            return [
                ua.Variant(False, ua.VariantType.Boolean),
                ua.Variant(total_actual, ua.VariantType.UInt32),
                ua.Variant(f"No se puede completar palé: estado PackML={estado_actual}", ua.VariantType.String),
            ]

        nuevo_total = total_actual + 1
        await pale_disponible.write_value(False)
        await prod_processed_count.write_value(ua.Variant(nuevo_total, ua.VariantType.UInt32))
        asyncio.create_task(reponer_pale())

        return [
            ua.Variant(True, ua.VariantType.Boolean),
            ua.Variant(nuevo_total, ua.VariantType.UInt32),
            ua.Variant(f"Palé #{nuevo_total} completado. Reponiendo palé vacío...", ua.VariantType.String),
        ]

    await linea.add_method(
        idx,
        "CompletarPale",
        completar_pale,
        [],
        [ua.VariantType.Boolean, ua.VariantType.UInt32, ua.VariantType.String],
    )

    print("Servidor OPC UA PLC de línea escuchando en opc.tcp://localhost:4841/plc/linea")
    print("Comandos disponibles:")
    print("  r -> PackML Execute (reanudar y limpiar alarma A&C)")
    print("  p -> PackML Held (pausar)")
    print("  s -> PackML Stopped (parada normal + aviso A&C)")
    print("  e -> PackML Aborted (EMERGENCIA + alarma crítica A&C)")
    print("  l -> Cambiar TipoCajaLote (alterna Caja_Tipo_A / Caja_Tipo_B)")
    print("  v -> Ver estado actual de las variables")
    print("  q -> Salir")

    async with server:
        # Activar histórico de datos y eventos (siempre DENTRO de async with server)
        await activar_historico(
            server,
            linea,
            [packml_state, prod_processed_count, device_health, pale_disponible, tipo_caja_lote],
        )

        while True:
            try:
                cmd = (await asyncio.to_thread(input, "\nPLC> ")).strip().lower()
            except EOFError:
                await asyncio.sleep(1)
                continue

            if cmd == "r":
                await set_estado_packml("Execute", "NORMAL", "")
                await emitir_alarma_ac(
                    evgen,
                    source_name="Linea1",
                    condition_name="ParadaEmergencia",
                    message="Línea reanudada (PackML Execute). Alarma limpiada.",
                    severity=100,
                    active=False,
                    acked=True,
                )
                print("-> Línea en Execute (alarma A&C limpiada).")
            elif cmd == "p":
                await set_estado_packml("Held", "CHECK_FUNCTION", "Pausa manual desde consola")
                print("-> Línea en Held (pausada).")
            elif cmd == "s":
                await set_estado_packml("Stopped", "CHECK_FUNCTION", "Parada normal desde consola")
                await emitir_alarma_ac(
                    evgen,
                    source_name="Linea1",
                    condition_name="ParadaLinea",
                    message="Parada normal desde consola",
                    severity=500,
                    active=True,
                )
                print("-> Línea en Stopped (aviso A&C emitido).")
            elif cmd == "e":
                await set_estado_packml("Aborted", "FAILURE", "Parada de emergencia desde consola")
                await emitir_alarma_ac(
                    evgen,
                    source_name="Linea1",
                    condition_name="ParadaEmergencia",
                    message="Parada de emergencia activada desde consola",
                    severity=900,
                    active=True,
                )
                print("-> EMERGENCIA activada (Aborted + alarma crítica A&C).")
            elif cmd == "l":
                actual = await tipo_caja_lote.read_value()
                nuevo = "Caja_Tipo_B" if actual == "Caja_Tipo_A" else "Caja_Tipo_A"
                await tipo_caja_lote.write_value(nuevo)
                print(f"-> TipoCajaLote cambiado a {nuevo}.")
            elif cmd == "v":
                estado_txt = (await packml_state.read_value()).Text
                salud_val = await device_health.read_value()
                salud_txt = DEVICE_HEALTH_NAMES.get(salud_val, str(salud_val))
                print(
                    f"CurrentState(PackML)={estado_txt} | "
                    f"ProdProcessedCount={await prod_processed_count.read_value()} | "
                    f"DeviceHealth={salud_txt} ({salud_val}) | "
                    f"PaleDisponible={await pale_disponible.read_value()} | "
                    f"TipoCajaLote={await tipo_caja_lote.read_value()} | "
                    f"StopReason='{await stop_reason.read_value()}'"
                )
            elif cmd == "q":
                print("Cerrando servidor PLC...")
                break
            elif cmd != "":
                print("Comando no reconocido. Usa: r, p, s, e, l, v, q")


if __name__ == "__main__":
    asyncio.run(main())
