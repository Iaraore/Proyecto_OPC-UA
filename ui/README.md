# Panel de control T2.10

Panel web de solo lectura para el servidor OPC UA del middleware. Se ejecuta
como proceso independiente y usa la cuenta operador para no disponer de
permisos de escritura ni de llamada a métodos.

## Preparación

Desde la raíz del repositorio, prepara un entorno e instala las dependencias:

    python -m venv .venv-ui
    .\.venv-ui\Scripts\Activate.ps1
    python -m pip install -r ui/requirements.txt

El panel necesita los certificados locales del proyecto:

    pki/own/certs/client_cert.der
    pki/own/private/client_key.pem
    pki/own/certs/server_cert.der

La carpeta pki y las claves privadas están excluidas de Git. Prepara estos
archivos siguiendo la guía principal del repositorio.

En este clon ya están creadas las carpetas y copiados los dos certificados
públicos. Todavía faltan las claves privadas correspondientes:

    pki/own/private/server_key.pem
    pki/own/private/client_key.pem

Pídele al compañero que preparó la seguridad que te ayude a instalar esas
claves locales que corresponden a los certificados del proyecto. No las
pegues en el chat ni las subas al repositorio.

## Arranque

Con los servidores fuente y el middleware en marcha, ejecuta desde la raíz:

    streamlit run ui/app.py

Abre la dirección local que muestra Streamlit, normalmente
http://localhost:8501. En el panel lateral, introduce el usuario operador y
su contraseña de desarrollo configurada en servers/server_seguro.py.
El endpoint por defecto es
opc.tcp://localhost:4850/middleware/supervision. Se puede cambiar mediante
la variable de entorno OPCUA_ENDPOINT.

El panel refresca los valores cada dos segundos. Si se selecciona el modo Demo,
la pantalla muestra valores ficticios y los marca expresamente como demo. En
modo OPC UA, si falta algún certificado o nodo, el mensaje aparece en pantalla.

## Datos que muestra

- Estado general, alerta, causa y hora simulada.
- KPIs de cajas/hora, palés/hora y eficiencia.
- Estado del PLC, la cinta y el robot, y conexiones de los tres servidores.
- Acumulación, velocidad, cajas paletizadas, palés completados y detalles del
  palé y del robot.
- Gráficos de las últimas 300 muestras de esta sesión y descarga en CSV.
