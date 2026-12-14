# Panel de control OPC UA

Panel web de solo lectura para el servidor de supervisión del puerto 4850. Se
conecta con el usuario operador, certificado de cliente y canal cifrado.

## Arranque

Desde la raíz del repositorio, activa el entorno Python del proyecto e instala
las dependencias si aún no están instaladas:

    .\.venv\Scripts\Activate.ps1
    python -m pip install -r ui/requirements.txt

Arranca el panel con:

    streamlit run ui/app.py

Abre la dirección local indicada por Streamlit (normalmente
http://localhost:8501). En la barra lateral introduce el usuario `operador` y
su contraseña. El endpoint por defecto es
`opc.tcp://localhost:4850/middleware/supervision`; se puede cambiar con
`OPCUA_ENDPOINT`.

## Arranque local de la demo

Para ver datos reales en Windows, abre cuatro ventanas de PowerShell en la
carpeta raíz del repositorio. Ejecuta un comando en cada ventana y déjalas
abiertas:

1. PLC:

       .\.venv\Scripts\python.exe servers\plc_linea.py

2. Cinta y sensores:

       .\.venv\Scripts\python.exe servers\cinta_sensores.py

3. Middleware:

       .\.venv\Scripts\python.exe middleware\middleware_supervision.py

4. Panel:

       .\.venv\Scripts\streamlit.exe run ui\app.py

Después abre `http://localhost:8501` y selecciona **Servidor OPC UA**. Si no
se inicia RobotStudio o el servidor robot, el panel lo mostrará desconectado;
PLC y cinta pueden seguir funcionando. Para cerrar cada proceso, pulsa
`Ctrl+C` en su ventana.

El panel necesita los certificados locales de `pki/own/certs/` y la clave
privada de cliente en `pki/own/private/client_key.pem`. La carpeta `pki/` y las
claves privadas están excluidas de Git. No copies una clave privada al
repositorio ni la compartas por el chat.

## Qué muestra

- Estado general, motivo de alerta y KPIs de producción.
- Estado PackML de la línea, contador de producción y salud DI de los equipos.
- Velocidad y acumulación de la cinta, y los datos disponibles del robot
  Robotics.
- Alarmas A&C recientes con hora, origen, mensaje, severidad, estado y
  reconocimiento.
- Consulta bajo demanda del histórico nativo OPC UA de las últimas 1, 6, 24 o
  72 horas. Los datos se pueden ver en una gráfica y descargar en CSV; los
  eventos pasados aparecen en una tabla.

El panel actualiza las lecturas cada dos segundos. El histórico se consulta
cuando se pulsa **Consultar histórico OPC UA**. El middleware T3.0b del puerto
4850 publica los nodos estándar y ofrece `HistoryRead` para datos y eventos.

El modo Demo no conecta con la planta ni representa datos reales.
