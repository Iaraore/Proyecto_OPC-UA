# 🏭 Proyecto OPC UA — Control de Producción Distribuida y Paletización

<p align="center">
  <img src="https://img.shields.io/badge/Protocolo-OPC%20UA-00599C?style=for-the-badge&logo=opcfoundation&logoColor=white" alt="OPC UA"/>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/Library-asyncua-2E7D32?style=for-the-badge" alt="asyncua"/>
  <img src="https://img.shields.io/badge/Modelado-UaModeler%201.8.2-FF6F00?style=for-the-badge" alt="UaModeler"/>
  <img src="https://img.shields.io/badge/Companion%20Specs-DI%20%7C%20IA%20%7C%20Machinery%20%7C%20Robotics%20%7C%20PackML-6A1B9A?style=for-the-badge" alt="Companion Specs"/>
  <img src="https://img.shields.io/badge/Seguridad-Basic256Sha256%20%7C%20RBAC-B71C1C?style=for-the-badge" alt="Seguridad"/>
</p>

> Sistema de supervisión y control distribuido basado en **OPC UA** para una celda de paletización industrial, integrando modelado de información estándar (`UANodeSet`), servidor seguro con cifrado y control de acceso basado en roles (**RBAC**), middleware e integración con **RobotStudio**.

---

## 📋 Tabla de Contenidos

- [Arquitectura General](#-arquitectura-general)
- [Estructura del Repositorio](#-estructura-del-repositorio)
- [Modelo de Información OPC UA](#-modelo-de-información-opc-ua)
- [Seguridad y Control de Roles (RBAC)](#-seguridad-y-control-de-roles-rbac)
- [Instalación y Puesta en Marcha](#-instalación-y-puesta-en-marcha)
- [Pruebas de Seguridad y Roles](#-pruebas-de-seguridad-y-roles)
- [Estado del Proyecto](#-estado-del-proyecto)

---

## 🏗️ Arquitectura General

```mermaid
flowchart TB
    subgraph Supervision["👁️ Capa de Supervisión (Clientes OPC UA)"]
        OP["Operador (Solo lectura)"]
        SUP["Supervisor (Lectura / Escritura / Métodos)"]
        CLI["Prosys OPC UA Browser / test_middleware.py / ui/"]
    end

    subgraph Middleware["🧠 Middleware OPC UA — Puerto 4850 (middleware_supervision.py)"]
        SRV4850["Servidor Consolidado + RBAC + Basic256Sha256\n(Supervision1, Linea1, Cinta1, Robot1 + Alarmas Nativas)"]
        ENG["Motor Analítico y Control Bidireccional\n(KPIs, Starvation/Blocking, Reloj Simulado, CSV)"]
        CLIMW["Clientes DataChange + Reconexión Automática"]
        SRV4850 <--> ENG <--> CLIMW
    end

    subgraph Planta["🏭 Servidores Fuente (Capa de Planta)"]
        PLC["PLC de Línea — 4841\n(plc_linea.py | PackML/DI/Machinery)"]
        CINTA["Cinta y Sensores — 4842\n(cinta_sensores.py | DI)"]
        ROBOT["ABB RobotStudio — 4840\n(Robot1 | Robotics)"]
    end

    Supervision <-->|"Basic256Sha256 + RBAC"| SRV4850
    CLIMW <-->|"DataChange / PararLinea"| PLC
    CLIMW <-->|"DataChange / AjustarVelocidad"| CINTA
    CLIMW <-->|"DataChange / CambiarProgramaRobot"| ROBOT
```

---

## 📁 Estructura del Repositorio

```text
Proyecto_OPC-UA/
├── certs/                              # Certificados X.509 públicos (.der)
│   ├── server_cert.der                 # Certificado del servidor (CN=ServidorOPCUA, O=UPV)
│   └── client_cert.der                 # Certificado del cliente  (CN=ClienteOPCUA, O=UPV)
├── docs/                               # Documentación técnica del proyecto
│   └── pendiente_sprint3.md            # Checklist y estado detallado del Sprint 3
├── middleware/                         # Middleware OPC UA de supervisión y control (T2.7–T2.9)
│   ├── config.json                     # Endpoints, credenciales, umbrales y reloj simulado
│   ├── middleware_supervision.py       # Punto de entrada principal (puerto 4850)
│   ├── opcua_clients.py                # Clientes asyncua, suscripciones DataChange y reconexión
│   ├── analytics_control.py            # KPIs, detección Starvation/Blocking y control bidireccional
│   ├── supervision_server.py           # Servidor 4850 consolidado, RBAC y alarmas nativas OPC UA
│   ├── plant_state.py                  # Estado compartido, reloj simulado, helpers Variant y CSV
│   └── test_middleware.py              # Prueba de integración extremo a extremo (PLC + Cinta + MW)
├── models/                             # Modelos de información OPC UA (UaModeler)
│   ├── companion_specs/                # Companion Specifications oficiales (NodeSet2 XML + .ua)
│   │   ├── Opc.Ua.Di.NodeSet2.xml      # OPC 10000-100 — Devices (DI v1.05.0)
│   │   ├── Opc.Ua.IA.NodeSet2.xml      # OPC 40001-100 — Industrial Automation (IA v1.01.4)
│   │   ├── Opc.Ua.Machinery.NodeSet2.xml # OPC 40001-1 — Machinery (v1.04.1)
│   │   ├── Opc.Ua.Robotics.NodeSet2.xml  # OPC 40010-1 — Robotics (v1.02)
│   │   └── Opc.Ua.PackML.NodeSet2.xml  # OPC 30050 — PackML (v1.01)
│   └── ProyectoOPCUA/
│       ├── proyectoopcua.tt2pro        # Proyecto de UaModeler
│       ├── proyectoopcua.ua            # Modelo binario de UaModeler
│       └── proyectoopcua.xml           # Exportación estándar UANodeSet2 (XML)
├── robotstudio/                        # Recursos y proyecto de simulación ABB RobotStudio
├── servers/                            # Implementación de servidores OPC UA y tests
│   ├── cinta_sensores.py               # Servidor OPC UA de cinta y sensores (puerto 4842, XML + DI + RBAC + CLI)
│   ├── plc_linea.py                    # Servidor OPC UA del PLC de línea (puerto 4841, XML + PackML/DI/Machinery + RBAC + CLI)
│   ├── server_seguro.py                # Servidor OPC UA base seguro con RBAC (asyncua)
│   └── test_roles.py                   # Suite de pruebas de seguridad y permisos por rol
├── ui/                                 # Panel de control T2.10 (Streamlit)
│   ├── app.py                          # Cliente OPC UA seguro + monitorización e históricos
│   ├── requirements.txt                # Dependencias del panel
│   └── README.md                       # Guía de arranque
└── README.md
```

---

## 🧩 Modelo de Información OPC UA

Diseñado con **Unified Automation UaModeler 1.8.2** y exportado al estándar `UANodeSet` en [`models/ProyectoOPCUA/proyectoopcua.xml`](models/ProyectoOPCUA/proyectoopcua.xml).

- **Namespace URI:** `http://upv.es/paletizacion`
- **Versión del modelo:** `1.0.0` (basado en OPC UA `1.05.06`)
- **Companion Specifications integradas:** `DI` (`1.05.0`), `IA` (`1.01.4`), `Machinery` (`1.04.1`), `Robotics` (`1.02`) y `PackML` (`1.01`)

### Tipos de Objeto, Herencia e Instancias

| `ObjectType` | Hereda de (Companion Spec) | Instancia | Variables | Métodos |
| :--- | :--- | :--- | :--- | :--- |
| **`RobotType`** (`ns=1;i=1003`) | `Robotics:MotionDeviceType` | `Robot1` | `CajasEnPaleActual` (`UInt16`), `CajasPaletizadas` (`UInt32`), `CapaActual` (`UInt16`), `EstadoRobot` (`String`), `PatronActivo` (`String`), `PosicionEjes` (`Double[6]`), `ProgresoPale` (`Double`), `TiempoCicloCaja` (`Double`) | `CambiarProgramaRobot(...)` |
| **`LineaProduccionType`** (`ns=1;i=1009`) | `PackML:PackMLBaseObjectType` + `Machinery:MachineIdentificationType` (`Identification`) | `Linea1` | `AlarmaActiva` (`Boolean`), `CodigoAlarma` (`UInt16`), `EstadoLinea` (`String`), `MensajeAlarma` (`String`), `PalesCompletados` (`UInt32`), `PaleDisponible` (`Boolean`), `TipoCajaLote` (`String`) | `PararLinea(...)` |
| **`CintaType`** (`ns=1;i=1006`) | `DI:ComponentType` | `Cinta1` | `EstadoMarcha` (`Boolean`), `NivelAcumulacion` (`Double`), `SensorPresenciaToma` (`Boolean`), `VelocidadActual` (`Double`) | `AjustarVelocidad(NuevaVelocidad)` |
| **`SupervisionType`** (`ns=1;i=1012`) | `DI:FunctionalGroupType` | `Supervision1` | `EficienciaLinea` (`Double`), `EstadoGlobalProduccion` (`String`), `RendimientoCajasHora` (`Double`), `RendimientoPalesHora` (`Double`) | — |

### Orden de importación en `asyncua`

Para cargar el modelo completo en un servidor `asyncua`, los `NodeSet2.xml` deben importarse respetando el orden de dependencias:

```python
for spec in [
    "models/companion_specs/Opc.Ua.Di.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.IA.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.Machinery.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.Robotics.NodeSet2.xml",
    "models/companion_specs/Opc.Ua.PackML.NodeSet2.xml",
]:
    await server.import_xml(spec, strict_mode=False)

await server.import_xml("models/ProyectoOPCUA/proyectoopcua.xml", strict_mode=False)
```

---

## 🔐 Seguridad y Control de Roles (RBAC)

El servidor [`servers/server_seguro.py`](servers/server_seguro.py) implementa comunicaciones cifradas y control granular de permisos:

- **Endpoint:** `opc.tcp://0.0.0.0:4840/produccion/server/`
- **Application URI:** `urn:upv:opcua:server`
- **Política de seguridad:** `Basic256Sha256` (`SignAndEncrypt`) — las conexiones anónimas o sin cifrado (`None`) son **rechazadas automáticamente**.
- **Autenticación:** `UserNameIdentityToken` + certificados X.509 (`DER` / `PEM`).

### Matriz de Permisos

| Usuario | Rol OPC UA | Lectura (`Read`) | Escritura (`Write`) | Llamada a Métodos (`Call`) |
| :--- | :--- | :---: | :---: | :---: |
| `operador` | `UserRole.User` | ✅ Permitido | ❌ Bloqueado | ❌ Bloqueado |
| `supervisor` | `UserRole.Admin` | ✅ Permitido | ✅ Permitido | ✅ Permitido |
| *(Anónimo / `None`)* | — | ❌ Rechazado | ❌ Rechazado | ❌ Rechazado |

> El control se aplica mediante la regla personalizada `OperadorSoloLecturaRuleset`, que bloquea las peticiones `WriteRequest` y `CallRequest` para cualquier sesión con rol `UserRole.User`.

---

## 🚀 Instalación y Puesta en Marcha

### 1. Requisitos previos

- **Python 3.10+**
- Dependencias de Python:

```bash
pip install asyncua cryptography
```

### 2. Preparar la estructura PKI local

Por seguridad, las claves privadas (`.pem`) no se almacenan en el repositorio. Antes de ejecutar el servidor o los tests, coloca los certificados y sus claves privadas en la estructura esperada por los scripts:

```text
pki/
└── own/
    ├── certs/
    │   ├── server_cert.der   # Disponible en certs/server_cert.der
    │   └── client_cert.der   # Disponible en certs/client_cert.der
    └── private/
        ├── server_key.pem    # Clave privada local del servidor
        └── client_key.pem    # Clave privada local del cliente
```

### 3. Arrancar los servidores

**Servidor seguro base (`4840`):**
```bash
python3 servers/server_seguro.py
```

**Servidor PLC de línea (`4841`, con modelo XML completo, Companion Specs `DI`/`Machinery`/`PackML`, RBAC y consola interactiva):**
```bash
python3 servers/plc_linea.py
```

Endpoint del PLC: `opc.tcp://localhost:4841/plc/linea` (`Basic256Sha256` + `SignAndEncrypt`).  
Comandos en consola del PLC: `r` (`RUNNING`), `p` (`PAUSED`), `s` (`STOPPED`), `e` (emergencia `ALARM` código `103`), `l` (alternar `TipoCajaLote`), `v` (ver variables), `q` (salir).

**Servidor de cinta y sensores (`4842`, con modelo XML completo, Companion Spec `DI`, simulación física, `AjustarVelocidad` y consola de anomalías):**
```bash
python3 servers/cinta_sensores.py
```

Endpoint de la cinta: `opc.tcp://localhost:4842/cinta/sensores` (`Basic256Sha256` + `SignAndEncrypt`).  
Comandos en consola de la cinta: `a` (atasco), `b` (bajada de velocidad a `0.2 m/s`), `f` (falta de cajas), `p` (parar/reanudar marcha), `n` (modo normal), `v` (ver variables), `q` (salir).

**Middleware OPC UA de supervisión y control (`4850`, cliente multi-servidor + KPIs + control bidireccional + alarmas nativas + CSV):**
```bash
python3 middleware/middleware_supervision.py
```

Endpoint del middleware: `opc.tcp://localhost:4850/middleware/supervision` (`Basic256Sha256` + `SignAndEncrypt`).  
Histórico CSV generado en `middleware/historico_produccion.csv`. Para ejecutar la prueba de integración automática (arranca PLC, cinta y middleware):
```bash
python3 middleware/test_middleware.py
```

---

## 🧪 Pruebas de Seguridad y Roles

Con el servidor en ejecución, lanza el script de verificación en otra terminal:

```bash
python3 servers/test_roles.py
```

El script valida automáticamente los tres escenarios:
1. **Conexión insegura (`None`):** rechazada por el servidor.
2. **Rol `operador`:** lectura de `ConsignaVelocidad` correcta; escritura y llamada a `PararCelda` bloqueadas.
3. **Rol `supervisor`:** lectura, escritura de consigna (`80.0`) y ejecución del método `PararCelda` permitidas.

---

## 📌 Estado del Proyecto

- [x] Estructura base del repositorio y carpetas del proyecto
- [x] Modelado completo de la celda de paletización en **UaModeler** (`proyectoopcua.xml`)
- [x] Integración de **Companion Specifications** oficiales (`DI`, `IA`, `Machinery`, `Robotics` y `PackML`)
- [x] Certificados X.509 de servidor y cliente (`certs/`)
- [x] Servidor OPC UA seguro con `Basic256Sha256_SignAndEncrypt` y control de roles RBAC (`servers/server_seguro.py`)
- [x] Pruebas automáticas de seguridad y roles (`servers/test_roles.py`)
- [x] Carga de `models/ProyectoOPCUA/proyectoopcua.xml` + Companion Specs (`DI`, `Machinery`, `PackML`) en el servidor de PLC de línea (`servers/plc_linea.py`, puerto `4841`) con RBAC, `PararLinea`, `CompletarPale` y consola de control (validado en Prosys OPC UA Browser)
- [x] Servidor OPC UA de sensores y cinta transportadora (`servers/cinta_sensores.py`, puerto `4842`) con `CintaType`, Companion Spec `DI` (`DeviceHealth`), simulación física, `AjustarVelocidad` y consola de anomalías (validado en Prosys OPC UA Browser)
- [x] Middleware OPC UA de supervisión y control (`middleware/middleware_supervision.py`, puerto `4850`): clientes con suscripciones `DataChange` y reconexión automática, reloj simulado, histórico CSV, KPIs, detección de *Starvation*/*Blocking*, control bidireccional (`AjustarVelocidad`, `PararLinea`, `CambiarProgramaRobot`) y alarmas nativas OPC UA
- [x] Panel de control (ui/) implementado y conectado localmente al middleware; robot pendiente de RobotStudio/mock
- [ ] Integración con **RobotStudio**
- [ ] Documentación final en `docs/`
