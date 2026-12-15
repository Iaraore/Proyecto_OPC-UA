import asyncio
from asyncua import Client, ua

# Debe coincidir con el valor de USAR_SEGURIDAD en robotstudio_opcua_4840.py
USAR_SEGURIDAD = True
URL = "opc.tcp://localhost:4840"


async def buscar_nodo(nodo_padre, nombre_buscado, profundidad=0):
    if profundidad > 5:
        return None
    for hijo in await nodo_padre.get_children():
        bname = await hijo.read_browse_name()
        if bname.Name == nombre_buscado:
            return hijo
        encontrado = await buscar_nodo(hijo, nombre_buscado, profundidad + 1)
        if encontrado is not None:
            return encontrado
    return None


async def main():
    client = Client(url=URL)

    if USAR_SEGURIDAD:
        client.set_user("supervisor")
        client.set_password("supervisor123")
        await client.set_security_string(
            "Basic256Sha256,SignAndEncrypt,certs/client_cert.der,certs/client_key.pem"
        )

    print(f"Conectando a {URL} ...")
    async with client:
        print("Conectado correctamente a Robot1.\n")
        objects = client.nodes.objects

        robot_obj = await buscar_nodo(objects, "Robot1")
        nodo_estado = await buscar_nodo(objects, "EstadoRobot")
        nodo_cajas = await buscar_nodo(objects, "CajasPaletizadas")
        nodo_patron = await buscar_nodo(objects, "PatronActivo")
        nodo_pos = await buscar_nodo(objects, "ActualPosition")
        nodo_health = await buscar_nodo(objects, "DeviceHealth")
        metodo_prog = await buscar_nodo(objects, "CambiarProgramaRobot")

        if not nodo_estado or not nodo_patron:
            print("ERROR: No se encuentran las variables. Revisa la consola del servidor.")
            return

        print("--- LECTURA ACTUAL DE ROBOTSTUDIO ---")
        print(f"DeviceHealth       : {await nodo_health.read_value()}")
        print(f"EstadoRobot        : {await nodo_estado.read_value()}")
        print(f"CajasPaletizadas   : {await nodo_cajas.read_value()}")
        print(f"PatronActivo       : {await nodo_patron.read_value()}")
        print(f"ActualPosition [6] : {await nodo_pos.read_value()}\n")

        print("--- PRUEBA 1: Cambiar a PALET_2 por variable ---")
        await nodo_patron.write_value(ua.Variant("PALET_2", ua.VariantType.String))
        await asyncio.sleep(1)
        print(f"PatronActivo en RobotStudio -> {await nodo_patron.read_value()}")
        print("Mira RobotStudio: la siguiente caja irá al palé derecho (Place2).\n")

        await asyncio.sleep(4)

        if metodo_prog:
            print("--- PRUEBA 2: Volver a PALET_1 llamando a CambiarProgramaRobot() ---")
            respuesta = await robot_obj.call_method(
                metodo_prog, ua.Variant("PALET_1", ua.VariantType.String)
            )
            print(f"Respuesta del método -> {respuesta}")
            print("Mira RobotStudio: la siguiente caja volverá al palé izquierdo (Place1).")


if __name__ == "__main__":
    asyncio.run(main())