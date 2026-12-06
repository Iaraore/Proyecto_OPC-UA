import asyncio
from asyncua import Server, ua, uamethod
from server_seguro import OperadorSoloLecturaRuleset, CustomUserManager

async def main():
    
    server = Server(user_manager=CustomUserManager())
    await server.init()

    server.set_endpoint("opc.tcp://localhost:4842/cinta/sensores")

    await server.set_application_uri("urn:upv:opcua:server")
    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")
    server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],         
      permission_ruleset=OperadorSoloLecturaRuleset())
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
    cinta = await server.nodes.objects.get_child([f"{idx}:Cinta1"])

    velocidad_actual = await cinta.get_child([f"{idx}:VelocidadActual"]) 
    estado_marcha = await cinta.get_child([f"{idx}:EstadoMarcha"]) 
    nivel_acumulacion = await cinta.get_child([f"{idx}:NivelAcumulacion"])

    await velocidad_actual.write_value(ua.Variant(1.0, ua.VariantType.Double))
    await estado_marcha.write_value(True)
    await nivel_acumulacion.write_value(ua.Variant(20.0, ua.VariantType.Double))

    await cinta.add_property(idx_di, "Manufacturer", ua.LocalizedText("UPV - Entornos Operativos"))
    await cinta.add_property(idx_di, "Model", ua.LocalizedText("Cinta-Alimentacion-v1"))      
    await cinta.add_property(idx_di, "SerialNumber", "UPV-CINTA-001")
    device_health = await cinta.add_variable(idx_di, "DeviceHealth", "NORMAL")

    #Metodo ajustar velocidad
    metodo_vel = await cinta.get_child([f"{idx}:AjustarVelocidad"])

    @uamethod
    async def ajustar_velocidad(parent, nueva_velocidad):
        vel = float(nueva_velocidad)
        if 0.1 <= vel <= 2.0:
            await velocidad_actual.write_value(ua.Variant(vel, ua.VariantType.Double))
            return [
                ua.Variant(True, ua.VariantType.Boolean),
                ua.Variant(vel, ua.VariantType.Double),
                ua.Variant(f"Velocidad ajustada a {vel:.2f} m/s", ua.VariantType.String),
            ]
        else:
            vel_actual = float(await velocidad_actual.read_value())
            return [
                ua.Variant(False, ua.VariantType.Boolean),
                ua.Variant(vel_actual, ua.VariantType.Double),
                ua.Variant("Error: velocidad fuera de rango (0.1 - 2.0 m/s)", ua.VariantType.String),
            ]

    server.link_method(metodo_vel, ajustar_velocidad)

    estado_sim = {"modo": "NORMAL"}

    async def simular_cinta():
        while True:
            await asyncio.sleep(1)
            marcha = await estado_marcha.read_value()
            if not marcha:
                continue

            vel = float(await velocidad_actual.read_value())
            nivel = float(await nivel_acumulacion.read_value())
            modo = estado_sim["modo"]

            if modo == "ATASCO":
                nivel = min(100.0, nivel + 8.0)
                salud = "FAILURE"
            elif modo == "FALTA_CAJAS":
                nivel = max(0.0, nivel - 10.0)
                salud = "FAILURE"
            else:
                nivel = max(0.0, min(100.0, nivel + (vel - 1.0) * 5.0))
                if nivel >= 90.0:
                    salud = "FAILURE"
                elif nivel >= 75.0:
                    salud = "CHECK_FUNCTION"
                else:
                    salud = "NORMAL"
            
            await nivel_acumulacion.write_value(ua.Variant(round(nivel, 2),ua.VariantType.Double))                                                           
            await device_health.write_value(salud)

    print("Servidor OPC UA Cinta y Sensores escuchando en opc.tcp://localhost:4842/cinta/sensores")                                                 
    print("Comandos disponibles:")                                                            
    print("  a -> Inyectar ATASCO en cinta")                                                  
    print("  b -> Inyectar BAJADA de velocidad (0.2 m/s)")                                    
    print("  f -> Inyectar FALTA de cajas")                                                   
    print("  p -> Parar / reanudar cinta (EstadoMarcha)")                                     
    print("  n -> Volver a modo NORMAL")                                                      
    print("  v -> Ver estado actual de las variables")                                        
    print("  q -> Salir")

    async with server:                                                                        
        sim_task = asyncio.create_task(simular_cinta())                                       
        try:                                                                                  
            while True:                                                                       
                try:                                                                          
                    cmd = (await asyncio.to_thread(input, "\nCINTA> ")).strip().lower()       
                except EOFError:                                                              
                    await asyncio.sleep(1)                                                    
                    continue                                                                  
                                                                                                  
                if cmd == "a":
                    estado_sim["modo"] = "ATASCO"
                    print("-> Anomalía ATASCO activada (NivelAcumulacion subiendo, DeviceHealth=FAILURE).")
                elif cmd == "b":
                    await velocidad_actual.write_value(ua.Variant(0.2, ua.VariantType.Double))
                    print("-> Bajada de velocidad inyectada (VelocidadActual=0.2 m/s).")
                elif cmd == "f":
                    estado_sim["modo"] = "FALTA_CAJAS"
                    print("-> Anomalía FALTA DE CAJAS activada (NivelAcumulacion bajando a 0%, DeviceHealth=FAILURE).")
                elif cmd == "p":
                    actual = await estado_marcha.read_value()
                    await estado_marcha.write_value(not actual)
                    print(f"-> EstadoMarcha cambiado a {not actual}.")
                elif cmd == "n":
                    estado_sim["modo"] = "NORMAL"
                    await estado_marcha.write_value(True)
                    await velocidad_actual.write_value(ua.Variant(1.0, ua.VariantType.Double))
                    await nivel_acumulacion.write_value(ua.Variant(20.0, ua.VariantType.Double))
                    await device_health.write_value("NORMAL")
                    print("-> Cinta restaurada a modo NORMAL.")
                elif cmd == "v":
                    print(                                                                    
                        f"Modo={estado_sim['modo']} | "                                       
                        f"VelocidadActual={await velocidad_actual.read_value()} m/s | "       
                        f"EstadoMarcha={await estado_marcha.read_value()} | "                 
                        f"NivelAcumulacion={await nivel_acumulacion.read_value()}% | "        
                        f"DeviceHealth={await device_health.read_value()}"                    
                    )                                                                         
                elif cmd == "q":                                                              
                    print("Cerrando servidor de cinta...")                                    
                    break                                                                     
                elif cmd != "":                                                               
                    print("Comando no reconocido. Usa: a, b, f, p, n, v, q")                  
        finally:
            sim_task.cancel()
  

if __name__ == "__main__":
    asyncio.run(main())
