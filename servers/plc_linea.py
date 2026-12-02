import asyncio
from asyncua import Server, ua, uamethod
from server_seguro import OperadorSoloLecturaRuleset
async def main():

    server = Server()
    await server.init()

    server.set_endpoint("opc.tcp://localhost:4841/plc/linea")

    await server.set_application_uri("urn:upv:opcua:server")
    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")
    server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],         
      permission_ruleset=OperadorSoloLecturaRuleset())
    server.set.identity_tokens([ua.UserNameIdentityToken])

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

    #Recogemos las variables de la linea y las inicializamos
    estado_linea = await linea.get_child([f"{idx}:EstadoLinea"]) 
    pales_completados = await linea.get_child([f"{idx}:PalesCompletados"])
    pale_disponible = await linea.get_child([f"{idx}:PaleDisponible"]) 
    tipo_caja_lote = await linea.get_child([f"{idx}:TipoCajaLote"])
    alarma_activa = await linea.get_child([f"{idx}:AlarmaActiva"])
    codigo_alarma = await linea.get_child([f"{idx}:CodigoAlarma"])
    mensaje_alarma = await linea.get_child([f"{idx}:MensajeAlarma"]) 

    await estado_linea.write_value("Ejecutando")
    await pales_completados.write_value(ua.Variant(0, ua.VariantType.UInt32))
    await pale_disponible.write_value(True)
    await tipo_caja_lote.write_value("Caja_Tipo_A") 
    await alarma_activa.write_value(False)
    await codigo_alarma.write_value(ua.Variant(0, ua.VariantType.UInt16)) 
    await mensaje_alarma.write_value("") 

    #Registramos el método de parada de la línea
    metodo_parar = await linea.get_child([f"{idx}:PararLinea"])

    @uamethod
    async def parar_linea(parent, motivo, parada_emergencia):
