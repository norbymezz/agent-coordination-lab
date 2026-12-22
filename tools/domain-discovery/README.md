
# Domain Discovery

Herramienta para descubrir, describir y estructurar conocimiento sobre dominios técnicos y operativos que puedan utilizarse posteriormente en el sistema de coordinación de agentes.

El objetivo es construir una representación verificable de las funcionalidades disponibles en distintas aplicaciones y entornos, identificar sus significados operativos y generar propuestas de operaciones reutilizables.

## 1. Objetivos

Domain Discovery permite:

- Identificar entidades, interfaces, métodos, parámetros y relaciones técnicas.
- Construir modelos semánticos que representen conceptos y acciones del dominio.
- Generar propuestas de operaciones con parámetros, precondiciones, efectos, autorizaciones y criterios de verificación.
- Mantener evidencia y referencias a las fuentes utilizadas.
- Separar el conocimiento descubierto de las capacidades efectivamente habilitadas en el coordinador.

Domain Discovery no ejecuta operaciones del catálogo ni habilita automáticamente las funcionalidades descubiertas.

## 2. Arquitectura

La herramienta se organiza en los siguientes componentes:

```text
domain-discovery/
├── common/
│   ├── models/
│   └── schemas/
├── discovery/
│   ├── filesystem/
│   ├── powerpoint/
│   ├── word/
│   └── powershell/
├── builders/
│   ├── semantic/
│   └── operational/
├── scripts/
├── tests/
│   ├── common/
│   ├── discovery/
│   └── builders/
├── README.md
└── requirements.txt
```

### common

Contiene los modelos de datos y esquemas compartidos por los distintos componentes.

- `models/`: definiciones de los modelos Python.
- `schemas/`: esquemas JSON para validar las representaciones serializadas.

### discovery

Contiene exploradores técnicos específicos de cada dominio.

Cada explorador identifica las funcionalidades disponibles y produce información estructurada conforme al Technical Model.

Dominios previstos:

- File System.
- PowerPoint.
- Word.
- PowerShell.

### builders

Transforma la información técnica descubierta en modelos de mayor nivel.

- `semantic/`: construcción de modelos semánticos.
- `operational/`: generación de propuestas de operaciones.

Los builders no incorporan automáticamente operaciones al catálogo del coordinador.

### scripts

Contiene herramientas auxiliares para ejecutar exploraciones, procesar resultados y facilitar tareas de desarrollo.

### tests

Contiene pruebas independientes de los modelos compartidos, exploradores y builders.

## 3. Modelos de conocimiento

El sistema utiliza tres modelos relacionados, pero conceptualmente diferenciados.

### 3.1 Technical Model

Describe la estructura técnica de un dominio.

Incluye:

- Entidades.
- Miembros y funcionalidades.
- Parámetros y tipos.
- Relaciones entre entidades.
- Fuentes de información.
- Evidencias que respaldan los elementos descubiertos.

Representa qué funcionalidades existen y cómo se exponen técnicamente, sin atribuirles necesariamente un significado operativo.

Implementación actual:

`common/models/domain_models.py`

Esquema:

`common/schemas/technical-model.schema.json`

### 3.2 Semantic Model

Representa los conceptos y las acciones que tienen significado dentro de un dominio.

Incluye:

- Conceptos.
- Acciones.
- Parámetros semánticos.
- Conceptos de entrada y salida.
- Referencias a entidades y miembros técnicos.
- Relaciones entre conceptos y acciones.

Una acción semántica puede involucrar varios elementos técnicos. No existe necesariamente una correspondencia uno a uno entre métodos técnicos y acciones semánticas.

Implementación actual:

`common/models/semantic_models.py`

Esquema:

`common/schemas/semantic-model.schema.json`

### 3.3 Operational Proposals

Representa propuestas de operaciones que podrían incorporarse al sistema de coordinación.

Incluye:

- Identificación de la operación.
- Parámetros.
- Referencias semánticas y técnicas.
- Precondiciones.
- Efectos.
- Requisitos de autorización.
- Criterios de verificación.
- Estado de revisión.
- Evidencias.

Estados definidos:

| Estado | Significado |
|---|---|
| `proposed` | Propuesta generada. |
| `reviewed` | Propuesta revisada. |
| `rejected` | Propuesta rechazada. |
| `accepted_for_catalog_review` | Aceptada para evaluar su incorporación al catálogo. |

El último estado no significa que la operación esté habilitada ni que pueda ejecutarse.

Implementación actual:

`common/models/operational_models.py`

Esquema:

`common/schemas/operational-proposal.schema.json`

## 4. Flujo de construcción del conocimiento

El proceso general previsto es:

```text
Exploración técnica
       |
       v
Technical Model
       |
       v
Construcción semántica
       |
       v
Semantic Model
       |
       v
Generación de propuestas
       |
       v
Operational Proposals
       |
       v
Revisión
       |
       v
Evaluación para incorporación
al catálogo operativo
```

Las etapas pueden evolucionar independientemente.

El descubrimiento técnico no determina por sí mismo qué funcionalidades tienen utilidad operativa. La construcción semántica interpreta las capacidades técnicas y las propuestas identifican posibles operaciones reutilizables.

## 5. Relación con el coordinador

Domain Discovery es una herramienta de conocimiento y análisis. No reemplaza el catálogo operativo del coordinador.

El catálogo autoritativo permanece en:

`coordinator/catalog.py`

La incorporación de una operación requiere una revisión explícita de su definición y de sus contratos.

En particular, deben evaluarse:

- Parámetros y tipos.
- Precondiciones.
- Efectos.
- Autorizaciones necesarias.
- Criterios de verificación.
- Compatibilidad con la arquitectura de ejecución.

El conocimiento descubierto puede utilizarse posteriormente para mejorar la interpretación de objetivos y la planificación, pero no concede permisos de ejecución.

## 6. Fuentes técnicas por dominio

Los mecanismos de exploración dependerán de las interfaces disponibles.

| Dominio | Fuentes y mecanismos previstos |
|---|---|
| File System | Estructura de archivos, directorios, metadatos, rutas y permisos. |
| PowerPoint | COM Automation y Type Libraries. |
| Word | COM Automation y Type Libraries. |
| PowerShell | Cmdlets, parámetros, tipos de entrada y salida, módulos, proveedores y documentación. |

La exploración inicial del File System será exclusivamente de lectura. No deberá ejecutar operaciones mutantes ni modificar archivos o configuraciones.

## 7. Modelos y validaciones

Los modelos Python utilizan dataclasses inmutables (`frozen=True`) y validaciones en su construcción.

Entre las invariantes implementadas se encuentran:

- Campos obligatorios no vacíos.
- Tipos de datos esperados.
- Normalización de colecciones.
- Unicidad de identificadores.
- Validación de referencias internas cuando corresponde.
- Validación de estados admitidos.

Los esquemas JSON utilizan JSON Schema Draft 2020-12.

La validación se distribuye entre ambos niveles:

- JSON Schema valida estructura, tipos y restricciones locales.
- Los modelos Python validan invariantes adicionales y relaciones internas.

Dependencia:

```text
jsonschema>=4.18,<5
```

## 8. Estado de implementación

Actualmente están implementados:

- Modelo técnico.
- Modelo semántico.
- Modelo de propuestas operativas.
- Esquemas JSON correspondientes.
- Validaciones de modelos.
- Pruebas de los modelos y esquemas.

Estado de pruebas registrado:

| Componente | Pruebas |
|---|---:|
| Modelo técnico | 12 |
| Modelo semántico | 14 |
| Modelo operacional | 16 |
| Esquemas JSON | 5 |
| **Total** | **47** |

Las 47 pruebas fueron ejecutadas y aprobadas.

Todavía no están implementados los exploradores técnicos ni los builders de construcción semántica y operacional.

## 9. Ejecución de pruebas

Desde la raíz del repositorio:

```powershell
python -m unittest tools.domain-discovery.tests.common.test_domain_models tools.domain-discovery.tests.common.test_semantic_models tools.domain-discovery.tests.common.test_operational_models tools.domain-discovery.tests.common.test_schema_validation -v
```

## 10. Próximas etapas

El desarrollo seguirá un enfoque incremental:

1. Completar y estabilizar los modelos compartidos.
2. Implementar la exploración inicial del File System en modo de solo lectura.
3. Incorporar pruebas de los resultados de exploración.
4. Implementar exploradores técnicos de PowerPoint y Word.
5. Incorporar exploración de PowerShell.
6. Construir los modelos semánticos a partir de información técnica.
7. Generar propuestas operativas.
8. Definir el procedimiento de revisión e incorporación al catálogo del coordinador.

Cada etapa deberá contar con resultados estructurados, evidencias y pruebas verificables.
