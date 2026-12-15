# 🏭 Proyecto OPC UA — Control de Producción Distribuida y Paletización

<p align="center">
  <img src="https://img.shields.io/badge/Protocolo-OPC%20UA-00599C?style=for-the-badge&logo=opcfoundation&logoColor=white" alt="OPC UA"/>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/Library-asyncua-2E7D32?style=for-the-badge&logo=python&logoColor=white" alt="asyncua"/>
  <img src="https://img.shields.io/badge/Modelado-UaModeler%201.8.2-FF6F00?style=for-the-badge" alt="UaModeler"/>
  <img src="https://img.shields.io/badge/Companion%20Specs-DI%20%7C%20IA%20%7C%20Machinery%20%7C%20Robotics%20%7C%20PackML-6A1B9A?style=for-the-badge" alt="Companion Specs"/>
  <img src="https://img.shields.io/badge/Seguridad-Basic256Sha256%20%7C%20RBAC-B71C1C?style=for-the-badge" alt="Seguridad"/>
</p>

> Sistema distribuido de supervisión y control basado en **OPC UA** para una celda industrial de **paletización de cajas**, integrando modelado estándar `UANodeSet2` con las 5 **Companion Specifications** oficiales (`DI`, `IA`, `Machinery`, `Robotics` y `PackML`), eventos estándar **OPC UA Alarms & Conditions (Part 9)**, **Histórico nativo OPC UA**, seguridad **`Basic256Sha256` + RBAC**, middleware bidireccional, panel web en **Streamlit** e integración con **ABB RobotStudio**.

---

## 📋 Tabla de Contenidos

- [Arquitectura General](#-arquitectura-general)
- [Estructura del Repositorio](#-estructura-del-repositorio)
- [Modelo de Información OPC UA y Companion Specs](#-modelo-de-información-opc-ua-y-companion-specs)
- [Seguridad y Control de Roles (RBAC)](#-seguridad-y-control-de-roles-rbac)
- [Instalación y Preparación](#-instalación-y-preparación)
- [Guía de Simulación Completa](#-guía-de-simulación-completa)
- [Pruebas Automáticas](#-pruebas-automáticas)
- [Estado del Proyecto](#-estado-del-proyecto)

---

## 🏗️ Arquitectura General

```mermaid
flowchart TB
    subgraph Supervision["👁️ Capa de Supervisión (Clientes OPC UA)"]
        OP["Operador (Solo lectura)"]
        SUP["Supervisor (Lectura / Escritura / Métodos)"]
        CLI["Panel Web Streamlit (ui/app.py :8501) / Prosys OPC UA Browser"]
    end

    subgraph Middleware["🧠 Middleware OPC UA — Puerto 4850 (middleware_supervision.py)"]
        SRV4850["Servidor Consolidado + RBAC + Basic256Sha256\n(Supervision1, Linea1, Cinta1, Robot1 + A&C + Histórico OPC UA)"]
        ENG["Motor Analítico y Control Bidireccional\n(KPIs, Starvation/Blocking, Enclavamiento Parada PLC, Reloj Simulado, CSV)"]
        CLIMW["Clientes DataChange + Eventos A&C + Reconexión Automática"]
        SRV4850 <--> ENG <--> CLIMW
    end

    subgraph Planta["🏭 Servidores Fuente (Capa de Planta — Basic256Sha256 + RBAC + A&C + Histórico)"]
        ROBOT["Robot ABB — 4840\n(robotstudio_opcua_4840.py | RWS o --mock | Robotics/DI)"]
        PLC["PLC de Línea — 4841\n(plc_linea.py | PackML/DI/Machinery)"]
        CINTA["Cinta y Sensores — 4842\n(cinta_sensores.py | DI)"]
    end

    Supervision <-->|"Basic256Sha256 + RBAC"| SRV4850
    CLIMW <-->|"DataChange / A&C / CambiarProgramaRobot"| ROBOT
    CLIMW <-->|"DataChange / A&C / PararLinea"| PLC
    CLIMW <-->|"DataChange / A&C / AjustarVelocidad"| CINTA
```

---

## 📁 Estructura del Repositorio

```text
Proyecto_OPC-UA/
├── certs/                               # Certificados X.509 públicos (.der)
│   ├── server_cert.der                  # Certificado del servidor (CN=ServidorOPCUA, O=UPV)
│   └── client_cert.der                  # Certificado del cliente  (CN=ClienteOPCUA, O=UPV)
├── docs/                                # Documentación técnica y contexto del proyecto
│   └── CONTEXTO_IA.md                   # Especificación técnica completa para asistentes IA
├── middleware/                          # Middleware OPC UA de supervisión y control (puerto 4850)
│   ├── config.json                      # Endpoints, PKI, credenciales, umbrales y CSV
│   ├── middleware_supervision.py        # Punto de entrada principal (puerto 4850)
│   ├── opcua_clients.py                 # Clientes asyncua, DataChange, A&C y reconexión
│   ├── analytics_control.py             # KPIs, Starvation/Blocking y control bidireccional
│   ├── supervision_server.py            # Servidor 4850 consolidado, RBAC, A&C e Histórico OPC UA
│   ├── plant_state.py                   # Estado compartido, reloj simulado, helpers Variant y CSV
│   └── test_middleware.py               # Prueba de integración extremo a extremo
├── models/                              # Modelos de información OPC UA (UANodeSet2)
│   ├── companion_specs/                 # Companion Specifications oficiales (XML + .ua)
│   │   ├── Opc.Ua.Di.NodeSet2.xml       # OPC 10000-100 — Devices (DI v1.05.0)
│   │   ├── Opc.Ua.IA.NodeSet2.xml       # OPC 40001-100 — Industrial Automation (IA v1.01.4)
│   │   ├── Opc.Ua.Machinery.NodeSet2.xml# OPC 40001-1 — Machinery (v1.04.1)
│   │   ├── Opc.Ua.Robotics.NodeSet2.xml # OPC 40010-1 — Robotics (v1.02)
│   │   └── Opc.Ua.PackML.NodeSet2.xml   # OPC 30050 — PackML (v1.01)
│   └── ProyectoOPCUA/
│       ├── proyectoopcua.tt2pro         # Proyecto de UaModeler
│       ├── proyectoopcua.ua             # Modelo binario de UaModeler
│       └── proyectoopcua.xml            # Modelo UANodeSet2 XML con nodos estándar Companion Specs
├── robotstudio/                         # Paquete de estación ABB RobotStudio
│   └── Project_OPCUA.rspag
├── servers/                             # Servidores fuente OPC UA, A&C/Histórico y tests RBAC
│   ├── alarms_history.py                # Módulo común Alarms & Conditions (Part 9) + HistoryDict
│   ├── plc_linea.py                     # Servidor OPC UA PLC de línea (puerto 4841)
│   ├── cinta_sensores.py                # Servidor OPC UA Cinta y sensores (puerto 4842)
│   ├── robotstudio_opcua_4840.py        # Servidor OPC UA Robot ABB (puerto 4840, RWS real o --mock)
│   ├── server_seguro.py                 # Base de autenticación (CustomUserManager) y RBAC
│   ├── test_roles.py                    # Pruebas básicas de seguridad y roles
│   └── test_seguridad_rbac.py           # Validación completa de seguridad y matriz RBAC
├── ui/                                  # Panel web de monitorización (proceso independiente)
│   ├── app.py                           # Dashboard Streamlit conectado al puerto 4850
│   ├── requirements.txt                 # Dependencias Python del panel
│   └── README.md                        # Guía detallada de la interfaz
└── README.md
```

---

## 🧩 Modelo de Información OPC UA y Companion Specs

Exportado en [`models/ProyectoOPCUA/proyectoopcua.xml`](models/ProyectoOPCUA/proyectoopcua.xml) bajo el namespace propio **`http://upv.es/paletizacion`**, priorizando variables y tipos estándar de las 5 Companion Specifications:

| `ObjectType` (`Instancia`) | Herencia Companion Spec | Variables estándar (Companion Specs) | Variables propias (paletización) | Métodos |
| :--- | :--- | :--- | :--- | :--- |
| **`LineaProduccionType`** (`Linea1`) | `PackML:PackMLBaseObjectType` + `Machinery:MachineIdentificationType` | `DI:Identification` (`Manufacturer`, `Model`, `SerialNumber`, `Machinery:Location`), `DI:DeviceHealth` (`DeviceHealthEnumeration`), `PackML:PackMLVersion`, `PackML:UnitModeCurrent` (`ProductionMaintenanceModeEnum`), `PackML:CurrentState` (`FiniteStateVariableType`), `PackML:ProdProcessedCount` (`UInt32`), `PackML:StopReason` | `PaleDisponible` (`Boolean`), `TipoCajaLote` (`String`, **R/W**) | `PararLinea(Motivo, ParadaEmergencia)`, `CompletarPale()` |
| **`CintaType`** (`Cinta1`) | `DI:ComponentType` | `DI:Manufacturer`, `DI:Model`, `DI:SerialNumber`, `DI:DeviceHealth` (`DeviceHealthEnumeration`) | `VelocidadActual` (`Double`), `EstadoMarcha` (`Boolean`), `NivelAcumulacion` (`Double`) | `AjustarVelocidad(NuevaVelocidad)` |
| **`RobotType`** (`Robot1`) | `Robotics:MotionDeviceType` | `Robotics:ActualPosition` (`Double[6]`), `Robotics:MotionDeviceCategory`, `Robotics:InControl`, `DI:DeviceHealth`, `DI:Manufacturer`/`Model`/`SerialNumber` | `EstadoRobot`, `CajasPaletizadas` (`UInt32`), `CajasEnPaleActual` (`UInt16`), `CapaActual` (`UInt16`), `ProgresoPale`, `TiempoCicloCaja`, `PatronActivo` (`String`, **R/W**) | `CambiarProgramaRobot(NombrePatron)` |
| **`SupervisionType`** (`Supervision1`) | `DI:FunctionalGroupType` | `DI:Manufacturer`, `DI:Model`, `DI:SerialNumber`, `DI:DeviceHealth` | `EstadoGlobalProduccion`, `RendimientoCajasHora`, `RendimientoPalesHora`, `EficienciaLinea` + nodos de alerta/conexiones | — |

- **Alarmas estándar:** todos los servidores y el middleware emiten eventos conformes a **OPC UA Alarms & Conditions (Part 9)** (`OffNormalAlarmType` con `ActiveState`, `AckedState`, `EnabledState`, `Retain`, `Severity`, `SourceName`, `ConditionName`, `Message`).
- **Histórico nativo OPC UA:** habilitado (`HistoryRead` en datos y eventos) para consulta directa mediante `read_raw_history()` y `read_event_history()` desde Prosys OPC UA Browser y el panel web `ui/app.py`.

---

## 🔐 Seguridad y Control de Roles (RBAC)

Todos los endpoints (`4840`, `4841`, `4842` y `4850`) aplican cifrado obligatorio **`Basic256Sha256` (`SignAndEncrypt`)**, `ApplicationURI = urn:upv:opcua:server` y `UserNameIdentityToken`:

| Usuario | Contraseña | Rol OPC UA | Lectura (`Read` / `HistoryRead`) | Escritura (`Write`) | Métodos (`Call`) |
| :--- | :--- | :--- | :---: | :---: | :---: |
| `operador` | `op1234` | `UserRole.User` | ✅ Permitido | ❌ Bloqueado | ❌ Bloqueado |
| `supervisor` | `sup1234` | `UserRole.Admin` | ✅ Permitido | ✅ Permitido | ✅ Permitido |
| *(Anónimo / `None`)* | — | — | ❌ Rechazado | ❌ Rechazado | ❌ Rechazado |

---

## 🚀 Instalación y Preparación

### 1. Requisitos previos
- **Python 3.10+**
- Instalar dependencias (desde la raíz del repositorio):

```bash
pip install asyncua cryptography requests
pip install -r ui/requirements.txt
```

### 2. Preparar la carpeta `pki/` local
Por seguridad, las claves privadas (`.pem`) y `pki/` no están en Git. Crea esta estructura local antes de arrancar:

```text
pki/
└── own/
    ├── certs/
    │   ├── server_cert.der   # Copiar desde certs/server_cert.der
    │   └── client_cert.der   # Copiar desde certs/client_cert.der
    └── private/
        ├── server_key.pem    # Clave privada local del servidor
        └── client_key.pem    # Clave privada local del cliente
```

---

## ▶️ Guía de Simulación Completa

Abre **5 terminales** situadas en la raíz del repositorio (`cd ~/Proyecto_OPC-UA`) y ejecuta cada proceso:

### Terminal 1 — PLC de línea (`opc.tcp://localhost:4841/plc/linea`)
```bash
python3 servers/plc_linea.py
```
- **Consola `PLC>`:** `r` (`Execute`, limpia alarma A&C) · `p` (`Held`) · `s` (`Stopped` + aviso A&C) · `e` (`Aborted` + emergencia A&C) · `l` (alterna `TipoCajaLote` `Caja_Tipo_A`/`Caja_Tipo_B`) · `v` (ver estado) · `q` (salir).

### Terminal 2 — Cinta y sensores (`opc.tcp://localhost:4842/cinta/sensores`)
```bash
python3 servers/cinta_sensores.py
```
- **Consola `CINTA>`:** `a` (atasco + alarma A&C) · `b` (bajada velocidad a `0.2 m/s`) · `f` (falta de cajas + alarma A&C) · `p` (parar/reanudar marcha) · `n` (modo normal, limpia alarma) · `v` (ver estado) · `q` (salir).

### Terminal 3 — Robot ABB (`opc.tcp://localhost:4840/robotstudio`)
- **Con ABB RobotStudio real (RWS):**
  ```bash
  python3 servers/robotstudio_opcua_4840.py --rws-host <IP_WINDOWS>
  ```
  *(si RobotStudio está en el mismo equipo, omite `--rws-host`)*.
- **En modo simulado (plan de respaldo sin RobotStudio):**
  ```bash
  python3 servers/robotstudio_opcua_4840.py --mock
  ```
  - **Consola `ROBOT>`:** `n` (normal) · `w` (`WAITING_BOX` / inanición) · `e` (`ERROR` + alarma A&C) · `v` (ver estado) · `q` (salir).

### Terminal 4 — Middleware de supervisión (`opc.tcp://localhost:4850/middleware/supervision`)
```bash
python3 middleware/middleware_supervision.py
```
- Se conecta automáticamente a `4840`, `4841` y `4842` (reconexión cada 3 s), calcula KPIs, detecta *Starvation* / *Blocking* / parada de línea, ejecuta control bidireccional automático (`AjustarVelocidad`, `PararLinea`, `CambiarProgramaRobot`), emite alarmas A&C, guarda histórico OPC UA y genera `middleware/historico_produccion.csv`.

### Terminal 5 — Panel de control web (`http://localhost:8501`)
```bash
python3 -m streamlit run ui/app.py
```
- Abre **`http://localhost:8501`** en el navegador e inicia sesión en el panel lateral con **`operador`** / **`op1234`**.

### Opcional — Prosys OPC UA Browser
- Conecta a **`opc.tcp://localhost:4850/middleware/supervision`** (o directamente a `4841` / `4842` / `4840`) con **`Basic256Sha256` — `Sign & Encrypt`** y usuario `supervisor` / `sup1234` (o `operador` / `op1234`) para inspeccionar el árbol de nodos, la pestaña **Events** (A&C) y la pestaña **History**.

---

## 🧪 Pruebas Automáticas

Con las terminales anteriores cerradas, ejecuta desde la raíz del repositorio:

```bash
# 1. Integración extremo a extremo (PLC + Cinta + Middleware + A&C + Histórico OPC UA + CSV)
python3 middleware/test_middleware.py

# 2. Validación de seguridad Basic256Sha256 y matriz RBAC (operador vs. supervisor)
python3 servers/test_seguridad_rbac.py
```

---

## 📌 Estado del Proyecto

- [x] Modelo de información UANodeSet2 (`proyectoopcua.xml`) con 5 Companion Specifications integradas (`DI`, `IA`, `Machinery`, `Robotics`, `PackML`) y nodos estándar oficiales (`DeviceHealthEnumeration`, `ProductionMaintenanceModeEnum`, `FiniteStateVariableType`)
- [x] Seguridad `Basic256Sha256_SignAndEncrypt` + certificados X.509 + control de roles RBAC (`operador` / `supervisor`) en todos los servidores y middleware
- [x] Eventos estándar **OPC UA Alarms & Conditions (Part 9)** (`OffNormalAlarmType`) e **Histórico nativo OPC UA** (`HistoryRead` de datos y eventos)
- [x] Servidores fuente completos: PLC (`4841`), Cinta/Sensores (`4842`) y Robot ABB (`4840`, RWS real y modo `--mock`)
- [x] Middleware de supervisión y control bidireccional (`4850`) + histórico CSV + pruebas automáticas
- [x] Panel de control web independiente en Streamlit (`ui/app.py`, `8501`) con lectura de Companion Specs, alarmas A&C e histórico nativo OPC UA
- [x] Documentación técnica y contexto de arquitectura (`README.md`, `ui/README.md`, `docs/CONTEXTO_IA.md`)
