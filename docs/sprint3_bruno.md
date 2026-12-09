# Sprint 3 — panel de control (T2.10)

Se ha implementado un panel web sencillo con Streamlit. Se ejecuta en un proceso
separado y se conecta al servidor OPC UA de supervisión en el puerto 4850 con
canal cifrado y la cuenta operador, que tiene permisos de solo lectura.

La pantalla muestra el estado general y la causa de alerta, la hora simulada,
los indicadores de producción y los estados del robot, PLC y cinta. También
guarda las últimas 300 muestras de la sesión, grafica acumulación, velocidad,
cajas por hora y cajas paletizadas, y permite descargar el histórico en CSV.

## Cómo explicarlo en la review

1. «Este es el panel que he preparado para monitorizar la línea».
2. «El color de arriba indica si la producción está bien, degradada, bloqueada
   o parada. También aparece el motivo de la alerta».
3. «Aquí se ven los valores del robot, la cinta y el PLC, además de los datos
   de producción».
4. «Los gráficos se actualizan con las muestras nuevas y puedo descargar el
   histórico en CSV».
5. «Si todavía no están levantados los servidores, hay un modo demo con datos
   inventados, que aparece señalado en pantalla».

Las instrucciones de instalación y conexión están en ui/README.md. El panel se
validó en local contra el middleware 4850 con los certificados del proyecto y
mostró datos del PLC y la cinta. La fuente del robot no estaba activa, por lo
que esa parte debe repetirse cuando RobotStudio o el mock estén disponibles.
