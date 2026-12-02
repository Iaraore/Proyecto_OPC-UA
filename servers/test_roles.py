import asyncio
from asyncua import Client
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

URL = "opc.tcp://localhost:4840/produccion/server/"

async def probar_rol(usuario, password):
    print(f"\n--- Probando rol: {usuario} ---")
    client = Client(url=URL)
    client.set_user(usuario)
    client.set_password(password)
    await client.set_security(
        SecurityPolicyBasic256Sha256,
        certificate="pki/own/certs/client_cert.der",
        private_key="pki/own/private/client_key.pem",
        server_certificate="pki/own/certs/server_cert.der",
    )
    async with client:
        idx = await client.get_namespace_index("http://upv.es/produccion")
        celda = await client.nodes.objects.get_child([f"{idx}:CeldaRobot"])
        consigna = await celda.get_child([f"{idx}:ConsignaVelocidad"])

        print("Lectura OK -> Valor:", await consigna.read_value())

        try:
            await consigna.write_value(80.0)
            print("Escritura OK -> Consigna cambiada a 80.0")
        except Exception as e:
            print("Escritura BLOQUEADA ->", e)

        try:
            res = await celda.call_method(f"{idx}:PararCelda")
            print("Método PararCelda OK ->", res)
        except Exception as e:
            print("Método PararCelda BLOQUEADO ->", e)

async def main():
    print("--- Probando conexión insegura (None) ---")
    try:
        async with Client(url=URL):
            print("ERROR: Se conectó sin seguridad")
    except Exception as e:
        print("Conexión insegura RECHAZADA ->", type(e).__name__)

    await probar_rol("operador", "op1234")
    await probar_rol("supervisor", "sup1234")

asyncio.run(main())
