import asyncio
from asyncua import Server, ua, uamethod
from asyncua.server.user_managers import UserManager, User, UserRole
from asyncua.crypto.permission_rules import SimpleRoleRuleset

USERS_DB = {
    "operador": ("op1234", UserRole.User),
    "supervisor": ("sup1234", UserRole.Admin),
}

class CustomUserManager(UserManager):
    def get_user(self, iserver, username=None, password=None, certificate=None):
        if username in USERS_DB:
            stored_pass, role = USERS_DB[username]
            if password == stored_pass:
                return User(role=role)
        return None

class OperadorSoloLecturaRuleset(SimpleRoleRuleset):
    def check_validity(self, user, action_type_id, body):
        if user.role == UserRole.User and action_type_id.Identifier in (
            ua.ObjectIds.WriteRequest_Encoding_DefaultBinary,
            ua.ObjectIds.CallRequest_Encoding_DefaultBinary,
        ):
            return False
        return super().check_validity(user, action_type_id, body)

async def main():
    server = Server(user_manager=CustomUserManager())
    await server.init()

    server.set_endpoint("opc.tcp://0.0.0.0:4840/produccion/server/")
    await server.set_application_uri("urn:upv:opcua:server")

    await server.load_certificate("pki/own/certs/server_cert.der")
    await server.load_private_key("pki/own/private/server_key.pem")

    server.set_security_policy(
        [ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt],
        permission_ruleset=OperadorSoloLecturaRuleset()
    )
    server.set_identity_tokens([ua.UserNameIdentityToken])

    idx = await server.register_namespace("http://upv.es/produccion")
    celda = await server.nodes.objects.add_object(idx, "CeldaRobot")

    consigna = await celda.add_variable(idx, "ConsignaVelocidad", 50.0)
    await consigna.set_writable()

    @uamethod
    def parar_celda(parent):
        print("Parada de celda ejecutada por Supervisor.")
        return True

    await celda.add_method(idx, "PararCelda", parar_celda, [], [ua.VariantType.Boolean])

    print("Servidor OPC UA seguro escuchando en opc.tcp://0.0.0.0:4840/produccion/server/")
    async with server:
        while True:
            await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(main())
