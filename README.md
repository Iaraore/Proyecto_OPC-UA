# 🏭 Proyecto OPC UA — Control de Producción Distribuida y Paletización

<p align="center">
  <img src="https://img.shields.io/badge/Protocolo-OPC%20UA-00599C?style=for-the-badge&logo=opcfoundation&logoColor=white" alt="OPC UA"/>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/Library-asyncua-2E7D32?style=for-the-badge" alt="asyncua"/>
  <img src="https://img.shields.io/badge/Modelado-UaModeler%201.8.2-FF6F00?style=for-the-badge" alt="UaModeler"/>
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
flowchart LR
    subgraph Cliente["👤 Clientes OPC UA"]
        OP["Operador (Solo lectura)"]
        SUP["Supervisor (Lectura / Escritura / Métodos)"]
        TEST["test_roles.py / Prosys / UaExpert"]
    end

    subgraph Seguridad["🔐 Capa de Seguridad"]
        TLS["Basic256Sha256 - SignAndEncrypt"]
        AUTH["UserNameIdentityToken + Certificados X.509"]
        RBAC["OperadorSoloLecturaRuleset"]
    end

    subgraph Servidor["🖥️ Servidor OPC UA (asyncua)"]
        MODEL["Modelo de Información\nhttp://upv.es/paletizacion"]
        SRV["server_seguro.py"]
    end

    subgraph Planta["🤖 Planta / Simulación"]
        MW["Middleware"]
        RS["RobotStudio"]
    end

    Cliente --> Seguridad --> Servidor --> Planta
```

---

## 📁 Estructura del Repositorio

```text
Proyecto_OPC-UA/
├── certs/                              # Certificados X.509 públicos (.der)
│   ├── server_cert.der                 # Certificado del servidor (CN=ServidorOPCUA, O=UPV)
│   └── client_cert.der                 # Certificado del cliente  (CN=ClienteOPCUA, O=UPV)
├── docs/                               # Documentación técnica del proyecto
├── middleware/                         # Capa intermedia de comunicación / integración
├── models/                             # Modelos de información OPC UA (UaModeler)
│   └── ProyectoOPCUA/
│       ├── proyectoopcua.tt2pro        # Proyecto de UaModeler
│       ├── proyectoopcua.ua            # Modelo binario de UaModeler
│       └── proyectoopcua.xml           # Exportación estándar UANodeSet2 (XML)
├── robotstudio/                        # Recursos y proyecto de simulación ABB RobotStudio
├── servers/                            # Implementación del servidor OPC UA y tests
│   ├── server_seguro.py                # Servidor OPC UA seguro con RBAC (asyncua)
│   └── test_roles.py                   # Suite de pruebas de seguridad y permisos por rol
└── README.md
```

---

## 🧩 Modelo de Información OPC UA

Diseñado con **Unified Automation UaModeler 1.8.2** y exportado al estándar `UANodeSet` en [`models/ProyectoOPCUA/proyectoopcua.xml`](models/ProyectoOPCUA/proyectoopcua.xml).

- **Namespace URI:** `http://upv.es/paletizacion`
- **Versión del modelo:** `1.0.0` (basado en OPC UA `1.05.06`)

### Tipos de Objeto e Instancias

| `ObjectType` | Instancia | Variables | Métodos |
| :--- | :--- | :--- | :--- |
| **`CintaType`** (`ns=1;i=1006`) | `Cinta1` | `EstadoMarcha` (`Boolean`), `NivelAcumulacion` (`Double`), `SensorPresenciaToma` (`Boolean`), `VelocidadActual` (`Double`) | `AjustarVelocidad(NuevaVelocidad)` |
| **`LineaProduccionType`** (`ns=1;i=1009`) | `Linea1` | `AlarmaActiva` (`Boolean`), `CodigoAlarma` (`UInt16`), `EstadoLinea` (`String`), `MensajeAlarma` (`String`), `PalesCompletados` (`UInt32`), `PaleDisponible` (`Boolean`), `TipoCajaLote` (`String`) | `PararLinea(...)` |
| **`RobotType`** (`ns=1;i=1003`) | `Robot1` | `CajasEnPaleActual` (`UInt16`), `CajasPaletizadas` (`UInt32`), `CapaActual` (`UInt16`), `EstadoRobot` (`String`), `PatronActivo` (`String`), `PosicionEjes` (`Double`), `ProgresoPale` (`Double`), `TiempoCicloCaja` (`Double`) | `CambiarProgramaRobot(...)` |
| **`SupervisionType`** (`ns=1;i=1012`) | `Supervision1` | `EficienciaLinea` (`Double`), `EstadoGlobalProduccion` (`String`), `RendimientoCajasHora` (`Double`), `RendimientoPalesHora` (`Double`) | — |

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

### 3. Arrancar el servidor seguro

```bash
python3 servers/server_seguro.py
```

Salida esperada:

```text
Servidor OPC UA seguro escuchando en opc.tcp://0.0.0.0:4840/produccion/server/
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
- [x] Certificados X.509 de servidor y cliente (`certs/`)
- [x] Servidor OPC UA seguro con `Basic256Sha256_SignAndEncrypt` y control de roles RBAC (`servers/server_seguro.py`)
- [x] Pruebas automáticas de seguridad y roles (`servers/test_roles.py`)
- [ ] Carga directa de `models/ProyectoOPCUA/proyectoopcua.xml` en el servidor seguro
- [ ] Implementación del middleware e integración con **RobotStudio**
- [ ] Documentación final en `docs/`
