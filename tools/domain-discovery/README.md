# Domain Discovery

Herramienta para descubrir, describir y estructurar conocimiento sobre dominios técnicos y operativos que puedan utilizarse posteriormente en el sistema de coordinación de agentes.

El objetivo es construir representaciones verificables de las funcionalidades disponibles en aplicaciones y entornos, interpretar su significado y formular propuestas de operaciones reutilizables.

Domain Discovery es una herramienta de descubrimiento y construcción de conocimiento. No ejecuta operaciones del catálogo ni habilita automáticamente las funcionalidades descubiertas.

## 1. Objetivos y límites

Domain Discovery permite:

- Identificar entidades, interfaces, métodos, parámetros, tipos y relaciones técnicas.
- Representar conceptos y acciones con significado dentro de un dominio.
- Formular propuestas de operaciones con parámetros, precondiciones, efectos, autorizaciones y criterios de verificación.
- Mantener evidencia y trazabilidad hacia las fuentes utilizadas.
- Separar el conocimiento descubierto de las capacidades habilitadas en el coordinador.

El proceso se divide en etapas diferenciadas:

1. **Descubrir:** identificar funcionalidades y recursos existentes.
2. **Describir:** representarlos mediante un Technical Model.
3. **Interpretar:** construir un Semantic Model a partir de la información técnica.
4. **Proponer:** formular posibles operaciones reutilizables.
5. **Habilitar:** revisar e incorporar explícitamente operaciones al catálogo del coordinador.

Las etapas semántica y de propuestas operativas son objetivos del diseño, pero sus procesos de construcción automática todavía no están implementados.

## 2. Arquitectura y organización actual

La estructura versionada actual es:

```text
tools/domain-discovery/
├── common/
│   ├── models/
│   │   ├── domain_models.py
│   │   ├── semantic_models.py
│   │   └── operational_models.py
│   └── schemas/
│       ├── common.schema.json
│       ├── technical-model.schema.json
│       ├── semantic-model.schema.json
│       └── operational-proposal.schema.json
├── discovery/
│   └── powerpoint/
│       └── typelib-explorer/
│           ├── TypelibExplorer.csproj
│           └── Program.cs
├── tests/
│   └── common/
│       ├── test_domain_models.py
│       ├── test_semantic_models.py
│       ├── test_operational_models.py
│       └── test_schema_validation.py
├── README.md
└── requirements.txt
```

Esta estructura describe los componentes existentes, no todos los dominios o directorios previstos.

### common

Contiene los modelos de datos compartidos y los esquemas JSON que validan sus representaciones serializadas.

### discovery

Contiene exploradores técnicos específicos de cada dominio. Cada explorador produce información estructurada conforme al Technical Model.

Actualmente existe un explorador para la Type Library de PowerPoint. File System, Word y PowerShell son dominios previstos, todavía sin exploradores implementados.

### builders

La construcción semántica y la generación de propuestas operativas son etapas previstas. Todavía no existen builders implementados ni un proceso automático general que transforme descubrimientos técnicos en esos modelos.

### tests

Contiene las pruebas de los modelos comunes y sus esquemas. Las pruebas específicas de exploradores se incorporarán junto con cada implementación.

## 3. Modelos de conocimiento

El sistema utiliza tres modelos relacionados, pero conceptualmente diferenciados.

### 3.1 Technical Model

Describe la estructura técnica de un dominio:

- Entidades.
- Miembros y funcionalidades.
- Parámetros y tipos.
- Relaciones entre entidades.
- Fuentes de información.
- Evidencias que respaldan los elementos descubiertos.

Representa qué existe y cómo se expone técnicamente, sin atribuir necesariamente significado operativo.

Implementación: `common/models/domain_models.py`

Esquema: `common/schemas/technical-model.schema.json`

### 3.2 Semantic Model

Representa conceptos y acciones con significado dentro de un dominio:

- Conceptos.
- Acciones.
- Parámetros semánticos.
- Conceptos de entrada y salida.
- Referencias a entidades y miembros técnicos.
- Relaciones entre conceptos y acciones.

Una acción semántica puede involucrar varios elementos técnicos. No existe necesariamente una correspondencia uno a uno entre métodos técnicos y acciones semánticas.

Modelo: `common/models/semantic_models.py`

Esquema: `common/schemas/semantic-model.schema.json`

La definición del modelo está implementada; su construcción automática a partir de descubrimientos técnicos está pendiente.

### 3.3 Operational Proposals

Representa propuestas de operaciones que podrían incorporarse al sistema de coordinación:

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

Modelo: `common/models/operational_models.py`

Esquema: `common/schemas/operational-proposal.schema.json`

La definición del modelo está implementada; la generación automática de propuestas está pendiente.

## 4. Flujo de construcción del conocimiento

El flujo conceptual es:

```text
Descubrimiento técnico
        |
        v
  Technical Model
        |
        v
 Interpretación semántica
        |
        v
   Semantic Model
        |
        v
 Formulación de propuestas
        |
        v
 Operational Proposals
        |
        v
 Revisión explícita
        |
        v
Evaluación para incorporación
   al catálogo operativo
```

El descubrimiento técnico no determina por sí mismo qué funcionalidades tienen utilidad operativa. La interpretación semántica y la formulación de propuestas son actividades diferenciadas y deben conservar referencias trazables a la información técnica que las fundamenta.

## 5. Exploradores técnicos

### 5.1 PowerPoint Type Library Explorer

**Estado: implementado y ejecutado correctamente en el entorno de desarrollo.**

Ubicación:

`discovery/powerpoint/typelib-explorer/`

Tecnología: C# sobre .NET 9 para Windows.

El explorador inspecciona la Type Library registrada de Microsoft PowerPoint mediante interfaces de Type Library/COM, sin iniciar PowerPoint ni conectarse a una instancia abierta de la aplicación.

La ejecución reportada produjo:

- 338 entidades.
- 6528 miembros.
- 12 relaciones `implements`.
- Evidencia asociada a todas las relaciones detectadas.

El resultado local se genera en:

`artifacts/domain-discovery/powerpoint-typelib/technical-model.json`

El resultado fue validado contra el JSON Schema correspondiente. La compilación y la ejecución fueron verificadas.

**Alcance y limitaciones conocidas:**

- Las relaciones `implements` identificadas corresponden a interfaces implementadas por coclasses.
- La clasificación de herencia entre interfaces todavía está pendiente.
- La resolución exhaustiva de tipos externos todavía está pendiente.
- La inspección de la Type Library no equivale a descubrir ni ejecutar todas las operaciones posibles mediante COM Automation.
- La ruta de origen declarada en el modelo debe contrastarse con la ubicación real de la Type Library registrada; no debe asumirse que una ruta descriptiva hardcodeada es la ruta efectivamente resuelta.

Este explorador constituye la primera implementación concreta del proceso de descubrimiento técnico.

### 5.2 File System

**Estado: próximo explorador previsto; todavía no implementado.**

La primera versión tendrá alcance exclusivamente de lectura. Su objetivo será describir una selección acotada del sistema de archivos mediante el Technical Model.

El diseño deberá precisar límites de recorrido, profundidad, recursos incluidos y tratamiento de permisos y errores de acceso. No deberá ejecutar operaciones mutantes ni modificar archivos o configuraciones.

### 5.3 Word y PowerShell

**Estado: previstos; todavía no implementados.**

Sus mecanismos de descubrimiento se definirán al abordar cada dominio. No se presupone que deban utilizar el mismo mecanismo técnico que el explorador de PowerPoint.

## 6. Relación con el coordinador

Domain Discovery es independiente del catálogo operativo del coordinador.

El catálogo autoritativo permanece en:

`coordinator/catalog.py`

El conocimiento descubierto no concede permisos de ejecución ni modifica ese catálogo.

La incorporación de una operación requiere una revisión explícita de su definición y contratos, incluyendo:

- Parámetros y tipos.
- Precondiciones.
- Efectos.
- Autorizaciones necesarias.
- Criterios de verificación.
- Compatibilidad con la arquitectura de ejecución.

La etapa de habilitación es, por tanto, un proceso separado del descubrimiento y de la generación de propuestas.

## 7. Modelos, esquemas y validaciones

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

Dependencia principal:

```text
jsonschema>=4.18,<5
```

## 8. Estado de implementación y pruebas

### Implementado

- Modelos técnicos, semánticos y de propuestas operativas.
- Esquemas JSON correspondientes.
- Validaciones de modelos y esquemas.
- Pruebas de los modelos y esquemas comunes.
- PowerPoint Type Library Explorer.

### Pendiente

- File System Explorer de solo lectura.
- Pruebas automatizadas del resultado del explorador PowerPoint.
- Completar la clasificación de herencia entre interfaces y la resolución de tipos externos.
- Exploradores de Word y PowerShell.
- Builders para construir Semantic Models.
- Builders para generar Operational Proposals.
- Procedimiento de revisión e incorporación al catálogo.

### Suite de pruebas de modelos y esquemas

Conteo de pruebas reportado para la suite común:

| Componente | Pruebas |
|---|---:|
| Modelo técnico | 15 |
| Modelo semántico | 14 |
| Modelo operacional | 16 |
| Validación de esquemas | 7 |
| **Total** | **52** |

Las 52 pruebas fueron ejecutadas y aprobadas en el entorno de desarrollo. Este conteo corresponde a la suite común; no representa pruebas del explorador PowerPoint.

## 9. Ejecución de pruebas

Desde la raíz del repositorio, con el entorno Python y las dependencias instaladas:

```powershell
python -m pytest tools/domain-discovery/tests/common -v
```

## 10. Próximas etapas

La secuencia de trabajo prevista es:

1. Diseñar el alcance y la representación técnica del File System Explorer, exclusivamente de lectura.
2. Implementar el explorador y sus pruebas con resultados reproducibles y evidencia trazable.
3. Evaluar el Technical Model a partir de los dos dominios concretos: File System y PowerPoint.
4. Completar las limitaciones identificadas en el descubrimiento de PowerPoint cuando corresponda.
5. Abordar otros exploradores, como Word y PowerShell, según necesidades concretas.
6. Diseñar e implementar posteriormente la construcción semántica.
7. Diseñar e implementar la generación de propuestas operativas.
8. Definir la revisión e incorporación explícita de operaciones al catálogo del coordinador.

Cada etapa deberá contar con resultados estructurados, evidencias y pruebas verificables. La evolución de los modelos compartidos deberá apoyarse en necesidades observadas en exploradores reales, evitando generalizaciones prematuras.
