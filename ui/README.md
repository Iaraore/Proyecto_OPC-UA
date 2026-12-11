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
cuando se pulsa **Consultar histórico OPC UA**. Para que las alarmas y el
histórico aparezcan, el middleware del puerto 4850 debe publicar los nodos
estándar y tener habilitado `HistoryRead` para datos y eventos. Esa adaptación
corresponde a T3.0b.

El modo Demo no conecta con la planta ni representa datos reales.
