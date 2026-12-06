import asyncio
from asyncua import Server, ua, uamethod
from server_seguro import OperadorSoloLecturaRuleset, CustomUserManager

PACKML_STATES = {
    "RUNNING": "Execute",
    "PAUSED": "Held",
    "STOPPED": "Stopped",
    "ALARM": "Aborted",
}

async def main():

    server = Server(user_manager=CustomUserManager())
    await server.init()

    server.set_endpoint("opc.tcp://localhost:4841/plc/linea")

    await server.set_application_uri("urn:upv:opcua:server")
    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")
    server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],         
      permission_ruleset=OperadorSoloLecturaRuleset())
    server.set_identity_tokens([ua.UserNameIdentityToken])

    #Companion Specs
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
    linea = await server.nodes.objects.get_child([f"{idx}:Linea1"])

    #Indices de los Companion Specs
    idx_di = await server.get_namespace_index("http://opcfoundation.org/UA/DI/")
    idx_mach = await server.get_namespace_index("http://opcfoundation.org/UA/Machinery/")         
    idx_packml = await server.get_namespace_index("http://opcfoundation.org/UA/PackML/")

    #Recogemos las variables de la linea y las inicializamos
    estado_linea = await linea.get_child([f"{idx}:EstadoLinea"]) 
    pales_completados = await linea.get_child([f"{idx}:PalesCompletados"])
    pale_disponible = await linea.get_child([f"{idx}:PaleDisponible"]) 
    tipo_caja_lote = await linea.get_child([f"{idx}:TipoCajaLote"])
    alarma_activa = await linea.get_child([f"{idx}:AlarmaActiva"])
    codigo_alarma = await linea.get_child([f"{idx}:CodigoAlarma"])
    mensaje_alarma = await linea.get_child([f"{idx}:MensajeAlarma"])

    #Variables de identificación de la línea
    ident = await linea.add_object(idx_di, "Identification")
    await ident.add_property(idx_di, "Manufacturer", ua.LocalizedText("UPV - Entornos Operativos"))
    await ident.add_property(idx_di, "Model", ua.LocalizedText("PLC-Linea-Paletizacion"))         
    await ident.add_property(idx_di, "SerialNumber", "UPV-PLC-001")
    await ident.add_property(idx_mach, "Location", "Celda Paletizacion - Linea 1") 

    await linea.add_property(idx_packml, "PackMLVersion", "1.01")
    packml_state = await linea.add_variable(idx_packml, "CurrentState", ua.LocalizedText("Execute"))
    await linea.add_variable(idx_packml, "UnitModeCurrent", ua.LocalizedText("Production"))

    async def set_estado_linea(nuevo_estado):
        await estado_linea.write_value(nuevo_estado)
        await packml_state.write_value(ua.LocalizedText(PACKML_STATES[nuevo_estado]))

    #Damos valores iniciales a las variables de la línea
    await estado_linea.write_value("RUNNING")
    await pales_completados.write_value(ua.Variant(0, ua.VariantType.UInt32))
    await pale_disponible.write_value(True)
    await tipo_caja_lote.write_value("Caja_Tipo_A") 
    await alarma_activa.write_value(False)
    await codigo_alarma.write_value(ua.Variant(0, ua.VariantType.UInt16)) 
    await mensaje_alarma.write_value("")

    await tipo_caja_lote.set_writable() # Para que se pueda escribir desde el cliente OPC UA

    #Registramos el método de parada de la línea
    metodo_parar = await linea.get_child([f"{idx}:PararLinea"])

    @uamethod
    async def parar_linea(parent, motivo, parada_emergencia):
        if parada_emergencia:
            await set_estado_linea("ALARM")
            await alarma_activa.write_value(True)
            await codigo_alarma.write_value(ua.Variant(103, ua.VariantType.UInt16)) 
            await mensaje_alarma.write_value("Parada de emergencia activada")
        else:
            await set_estado_linea("STOPPED")
            await alarma_activa.write_value(False)
            await codigo_alarma.write_value(ua.Variant(101, ua.VariantType.UInt16)) 
            await mensaje_alarma.write_value("Parada normal de la línea")

        return  [
        ua.Variant(True, ua.VariantType.Boolean),
        ua.Variant(f"Línea detenida: {motivo}", ua.VariantType.String),
        ]                 
    server.link_method(metodo_parar, parar_linea) #Linkeamos el método de parada con la función parar_linea

    async def reponer_pale():
        await asyncio.sleep(3)
        if await estado_linea.read_value() == "RUNNING":
            await pale_disponible.write_value(True)

    @uamethod
    async def completar_pale(parent):
        estado = await estado_linea.read_value()
        total_actual = await pales_completados.read_value()

        if estado != "RUNNING":
            return [
                ua.Variant(False, ua.VariantType.Boolean),
                ua.Variant(total_actual, ua.VariantType.UInt32),
                ua.Variant(f"No se puede completar palé: línea en estado {estado}", ua.VariantType.String),
            ]

        nuevo_total = total_actual + 1
        await pale_disponible.write_value(False)
        await pales_completados.write_value(ua.Variant(nuevo_total, ua.VariantType.UInt32))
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
    print("  r  -> Estado RUNNING (reanudar y limpiar alarma)")
    print("  p  -> Estado PAUSED")
    print("  s  -> Estado STOPPED (parada normal)")
    print("  e  -> Activar EMERGENCIA (estado ALARM, código 103)")
    print("  l  -> Cambiar TipoCajaLote (alterna Caja_Tipo_A / Caja_Tipo_B)")
    print("  v  -> Ver estado actual de las variables")
    print("  q  -> Salir")

    async with server:
        while True:
            try:
                cmd = (await asyncio.to_thread(input, "\nPLC> ")).strip().lower()
            except EOFError:
                await asyncio.sleep(1)
                continue

            if cmd == "r":
                await set_estado_linea("RUNNING")
                await alarma_activa.write_value(False)
                await codigo_alarma.write_value(ua.Variant(0, ua.VariantType.UInt16))
                await mensaje_alarma.write_value("")
                print("-> Línea en RUNNING (alarma limpiada).")
            elif cmd == "p":
                await set_estado_linea("PAUSED")
                print("-> Línea en PAUSED.")
            elif cmd == "s":
                await set_estado_linea("STOPPED")
                await alarma_activa.write_value(False)
                await codigo_alarma.write_value(ua.Variant(101, ua.VariantType.UInt16))
                await mensaje_alarma.write_value("Parada normal desde consola")
                print("-> Línea en STOPPED (código 101).")
            elif cmd == "e":
                await set_estado_linea("ALARM")
                await alarma_activa.write_value(True)
                await codigo_alarma.write_value(ua.Variant(103, ua.VariantType.UInt16))
                await mensaje_alarma.write_value("Parada de emergencia activada desde consola")
                print("-> EMERGENCIA activada (ALARM, AlarmaActiva=True, código 103).")
            elif cmd == "l":
                actual = await tipo_caja_lote.read_value()
                nuevo = "Caja_Tipo_B" if actual == "Caja_Tipo_A" else "Caja_Tipo_A"
                await tipo_caja_lote.write_value(nuevo)
                print(f"-> TipoCajaLote cambiado a {nuevo}.")
            elif cmd == "v":
                print(
                    f"EstadoLinea={await estado_linea.read_value()} | "
                    f"PalesCompletados={await pales_completados.read_value()} | "
                    f"PaleDisponible={await pale_disponible.read_value()} | "
                    f"TipoCajaLote={await tipo_caja_lote.read_value()} | "
                    f"AlarmaActiva={await alarma_activa.read_value()} | "
                    f"CodigoAlarma={await codigo_alarma.read_value()} | "
                    f"MensajeAlarma='{await mensaje_alarma.read_value()}'"
                )
            elif cmd == "q":
                print("Cerrando servidor PLC...")
                break
            elif cmd != "":
                print("Comando no reconocido. Usa: r, p, s, e, l, v, q")

if __name__ == "__main__":
    asyncio.run(main())