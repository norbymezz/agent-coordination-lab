# Domain Discovery

Herramienta para descubrir, describir y estructurar conocimiento sobre dominios técnicos y operativos que puedan utilizarse posteriormente en el sistema de coordinación de agentes.

El objetivo es construir representaciones verificables de las funcionalidades disponibles en aplicaciones y entornos, interpretar su significado y formular propuestas de operaciones reutilizables. Esas propuestas pueden pasar por un proceso explícito de revisión y admisión al catálogo del coordinador.

Domain Discovery es una herramienta de descubrimiento y construcción de conocimiento. No ejecuta operaciones, no habilita automáticamente las funcionalidades descubiertas y no modifica por sí misma el catálogo operativo.

## 1. Objetivos y límites

Domain Discovery permite:

- Identificar entidades, interfaces, métodos, parámetros, tipos y relaciones técnicas.
- Describir recursos y estructuras de dominios mediante modelos técnicos.
- Representar conceptos y acciones con significado dentro de un dominio.
- Formular propuestas de operaciones con parámetros, precondiciones, efectos, autorizaciones y criterios de verificación.
- Mantener evidencia y trazabilidad hacia las fuentes utilizadas.
- Revisar explícitamente las propuestas.
- Preparar y aprobar candidatos para su admisión al catálogo.
- Materializar definiciones tipadas y generar fragmentos de código para revisión e incorporación manual.
- Separar el conocimiento descubierto de las capacidades habilitadas en el coordinador.

El proceso distingue las siguientes etapas:

1. **Descubrimiento técnico:** identificar funcionalidades y recursos existentes.
2. **Modelado técnico:** representarlos mediante un Technical Model.
3. **Interpretación semántica:** construir un Semantic Model a partir de la información técnica.
4. **Formulación:** generar Operational Proposals.
5. **Revisión:** evaluar explícitamente la calidad y suficiencia de cada propuesta.
6. **Admisión:** preparar un candidato, aprobarlo expresamente y materializar una definición de operación.
7. **Incorporación:** revisar e incorporar manualmente el resultado al catálogo operativo.

Las etapas son independientes. La finalización de una no implica que las posteriores se hayan completado.

La generación de modelos y propuestas no utiliza LLM. Los builders actuales realizan transformaciones estructurales y deterministas sobre información explícita de los modelos de entrada. No infieren propiedades operacionales que no estén respaldadas por esa información.

## 2. Arquitectura y organización

La estructura relevante es:

```text
agent-coordination-lab/
├── coordinator/
│   ├── catalog.py
│   └── catalog_admission.py
├── tests/
│   └── test_catalog_admission.py
├── tools/
│   └── domain-discovery/
│       ├── common/
│       │   ├── models/
│       │   │   ├── domain_models.py
│       │   │   ├── semantic_models.py
│       │   │   └── operational_models.py
│       │   └── schemas/
│       │       ├── common.schema.json
│       │       ├── technical-model.schema.json
│       │       ├── semantic-model.schema.json
│       │       ├── operational-proposal.schema.json
│       │       └── operational-proposal-review.schema.json
│       ├── discovery/
│       │   ├── filesystem/
│       │   │   └── explorer/
│       │   │       └── filesystem_explorer.py
│       │   └── powerpoint/
│       │       └── typelib-explorer/
│       │           ├── TypelibExplorer.csproj
│       │           └── Program.cs
│       ├── builders/
│       │   ├── semantic/
│       │   │   ├── filesystem/
│       │   │   │   └── filesystem_semantic_builder.py
│       │   │   └── powerpoint/
│       │   │       └── powerpoint_semantic_builder.py
│       │   └── operational/
│       │       └── operational_proposal_builder.py
│       ├── tests/
│       │   ├── common/
│       │   ├── discovery/
│       │   ├── builders/
│       │   └── integration/
│       │       └── test_domain_discovery_catalog_admission.py
│       ├── README.md
│       └── requirements.txt
└── artifacts/
    └── domain-discovery/
        └── powerpoint-typelib/
            └── technical-model.json
```

La estructura muestra los componentes relevantes, no todos los archivos auxiliares ni los directorios que podrían agregarse en el futuro.

### Responsabilidades

- `common`: modelos de datos, invariantes y esquemas compartidos.
- `discovery`: exploradores técnicos específicos de cada dominio.
- `builders/semantic`: transformación de modelos técnicos en modelos semánticos.
- `builders/operational`: generación estructural de propuestas operacionales.
- `coordinator/catalog_admission.py`: validación y proceso explícito de admisión al catálogo.
- `tests`: pruebas unitarias y de integración.

El módulo de admisión está ubicado en el coordinador porque la admisión afecta al límite entre conocimiento descubierto y catálogo operativo. Domain Discovery produce y valida los documentos de conocimiento; el coordinador conserva la autoridad sobre la admisión de operaciones.

## 3. Modelos de conocimiento

El sistema utiliza tres modelos relacionados, pero conceptualmente diferenciados.

### 3.1 Technical Model

Describe la estructura técnica de un dominio:

- Entidades.
- Miembros y funcionalidades.
- Parámetros y tipos.
- Atributos.
- Relaciones entre entidades.
- Fuentes de información.
- Evidencias que respaldan los elementos descubiertos.

Representa qué existe y cómo se expone técnicamente, sin atribuir necesariamente significado operativo.

Implementación:

`common/models/domain_models.py`

Esquemas:

- `common/schemas/common.schema.json`
- `common/schemas/technical-model.schema.json`

Los modelos utilizan dataclasses inmutables y validaciones de sus invariantes.

Los atributos técnicos representan valores escalares compatibles con JSON: cadenas, números finitos, booleanos o valores nulos. No representan estructuras arbitrarias de listas u objetos.

Las referencias a miembros técnicos se identifican mediante `TechnicalMemberReference`, que combina `entity_id` y `member_id`. No se utilizan identificadores globales de miembro que puedan resultar ambiguos entre entidades.

### 3.2 Semantic Model

Representa conceptos y relaciones con significado dentro de un dominio:

- Conceptos semánticos.
- Acciones.
- Parámetros semánticos.
- Conceptos de entrada y salida.
- Referencias a entidades y miembros técnicos.
- Relaciones entre conceptos.
- Reglas de interpretación.
- Evidencias que respaldan las interpretaciones.

Una acción semántica puede involucrar varios elementos técnicos. No existe necesariamente una correspondencia uno a uno entre métodos técnicos y acciones semánticas.

Implementación:

`common/models/semantic_models.py`

Esquema:

`common/schemas/semantic-model.schema.json`

El modelo permite validar su correspondencia con un Technical Model mediante:

`SemanticModel.validate_against(technical_model)`

La validación comprueba las referencias técnicas, las reglas de interpretación, las evidencias y la consistencia de las relaciones.

#### Semantic Model Builder: filesystem

Ubicación:

`builders/semantic/filesystem/filesystem_semantic_builder.py`

Función pública:

`build_filesystem_semantic_model(technical_model)`

Construye un Semantic Model a partir de un Technical Model filesystem.

Actualmente interpreta:

- Entidades técnicas `directory` como conceptos `Directory`.
- Entidades técnicas `file` como conceptos `File`.
- Relaciones técnicas `contains` como relaciones semánticas entre directorios y archivos o entre directorios.

Las interpretaciones conservan referencias a las entidades y relaciones técnicas que las fundamentan, junto con referencias a reglas de interpretación y evidencias.

El builder no genera acciones ni propuestas operativas, no modifica el Technical Model y no incorpora operaciones al catálogo.

Su alcance está limitado a las estructuras filesystem soportadas. Los tipos de entidades y relaciones no reconocidos producen errores explícitos.

#### Semantic Model Builder: PowerPoint

Ubicación:

`builders/semantic/powerpoint/powerpoint_semantic_builder.py`

Función pública:

`build_powerpoint_semantic_model(technical_model)`

Construye una primera interpretación semántica del dominio Microsoft PowerPoint a partir del Technical Model obtenido mediante Type Library Explorer.

La implementación identifica y valida las estructuras técnicas necesarias para interpretar la apertura de una presentación:

- `Presentations`.
- `_Presentation`.
- `Presentation`.
- `Slides`.
- El miembro `Presentations.Open`.
- El parámetro `FileName`.
- Las propiedades utilizadas para describir el objeto `Presentation` y su colección de diapositivas.

Produce:

- El concepto semántico `powerpoint.presentation`.
- La acción semántica `powerpoint.open_presentation`.
- El parámetro obligatorio `file_name`, de tipo semántico `string`.
- Las referencias técnicas estructuradas a las entidades y miembros involucrados.
- Una regla de interpretación y las evidencias correspondientes.

El builder valida el Semantic Model resultante contra el Technical Model de entrada.

Esta implementación modela la interpretación de una funcionalidad técnica. **No implementa la operación de apertura ni demuestra que pueda ejecutarse desde el coordinador.**

La construcción semántica para otros dominios y la ampliación de las acciones de PowerPoint siguen pendientes.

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

Implementación:

`common/models/operational_models.py`

Esquemas:

- `common/schemas/operational-proposal.schema.json`
- `common/schemas/operational-proposal-review.schema.json`

Los estados de una propuesta son:

| Estado | Significado |
|---|---|
| `proposed` | Propuesta generada, pendiente de revisión. |
| `rejected` | Propuesta rechazada durante la revisión explícita. |
| `accepted_for_catalog_review` | Propuesta aceptada como candidata a evaluación para el catálogo. |

La aceptación de una propuesta no significa que la operación esté incorporada al catálogo, habilitada ni que pueda ejecutarse.

#### Operational Proposal Builder

Ubicación:

`builders/operational/operational_proposal_builder.py`

Función pública:

`build_operational_proposal(technical_model, semantic_model, action_id)`

Cada SemanticAction produce una única OperationalProposal.

La transformación:

- Valida el Semantic Model contra el Technical Model.
- Copia el nombre y la descripción de la acción.
- Copia sus parámetros y evidencias.
- Conserva las referencias a entidades y miembros técnicos.
- Conserva la referencia a la SemanticAction de origen.
- Genera identificadores deterministas.
- Inicializa el estado como `proposed`.
- Valida la propuesta resultante contra ambos modelos.

No combina varias SemanticActions en una propuesta. Tampoco infiere precondiciones, efectos, requisitos de autorización ni criterios de verificación. Esos campos requieren definición y revisión posteriores.

La generación es estructural y determinista. No utiliza LLM.

#### Validación de Operational Proposals

El modelo implementa:

`OperationalProposal.validate_against(technical_model, semantic_model)`

Comprueba:

- Existencia de las acciones semánticas referenciadas.
- Existencia y correspondencia de las entidades técnicas respaldadas por esas acciones.
- Existencia y correspondencia de los miembros técnicos.
- Ausencia de referencias ambiguas a miembros técnicos.
- Existencia de los parámetros en las acciones semánticas referenciadas.
- Consistencia de las definiciones de parámetros, incluyendo tipos, obligatoriedad y valores predeterminados.
- Existencia de las fuentes de evidencia referenciadas.

La validación comprueba previamente la consistencia del Semantic Model respecto del Technical Model.

Estas verificaciones aseguran referencias e invariantes entre modelos. No convierten la propuesta en una operación ejecutable.

Las precondiciones, los efectos, los requisitos de autorización y los criterios de verificación son descripciones sujetas a revisión; no constituyen por sí mismos contratos ejecutables.

## 4. Revisión explícita de Operational Proposals

La revisión evalúa si una Operational Proposal define una operación funcional suficientemente clara, trazable y verificable como para ser considerada candidata a admisión en el catálogo.

Implementación:

`common/models/operational_models.py`

La revisión no ejecuta operaciones, no modifica el catálogo y no habilita capacidades en el coordinador.

Se evalúan cinco criterios:

| Criterio | Propósito |
|---|---|
| `operation_identity` | Determinar si la operación está identificada de manera concreta. |
| `operation_granularity` | Determinar si representa una operación funcional independiente desde la perspectiva del usuario. |
| `operational_contract` | Evaluar la definición de parámetros y comportamiento esperado. |
| `traceability` | Evaluar la trazabilidad hacia acciones semánticas, elementos técnicos y evidencias. |
| `verifiability` | Evaluar si es posible determinar si la operación se completó correctamente. |

Cada criterio recibe uno de tres resultados:

- `met`: el criterio está satisfecho.
- `not_met`: la información disponible demuestra que el criterio no se satisface.
- `insufficient_information`: no hay información suficiente para evaluarlo.

Cada resultado puede incluir observaciones.

La revisión se representa mediante dos modelos inmutables:

- `ReviewCriterionResult`: resultado individual de un criterio.
- `OperationalProposalReview`: decisión global, resultados de los cinco criterios y fundamento de la decisión.

La decisión puede ser:

- `accepted`: exige que todos los criterios estén satisfechos.
- `rejected`: requiere al menos un criterio no satisfecho o con información insuficiente.

La función:

`apply_operational_proposal_review()`

valida la propuesta contra los modelos técnico y semántico, comprueba la correspondencia entre propuesta y revisión y devuelve la propuesta con su nuevo estado junto con el registro de revisión.

Las transiciones posibles son:

| Decisión | Estado resultante |
|---|---|
| `accepted` | `accepted_for_catalog_review` |
| `rejected` | `rejected` |

Solo pueden revisarse propuestas en estado `proposed`.

La revisión no completa ni infiere precondiciones, efectos, autorizaciones o criterios de verificación faltantes. La insuficiencia de información se registra mediante los resultados y observaciones, sin alterar esos campos originales.

La función devuelve ambos objetos en memoria. No implementa persistencia ni transacciones sobre una base de datos.

## 5. Catalog Admission

La admisión al catálogo es una etapa independiente de la generación y revisión de propuestas.

Implementación:

`coordinator/catalog_admission.py`

Pruebas unitarias:

`tests/test_catalog_admission.py`

Su responsabilidad es validar que una propuesta aceptada pueda convertirse en una definición de operación compatible con el catálogo del coordinador, y exigir una aprobación explícita antes de materializarla.

El proceso se divide en cinco operaciones.

### 5.1 Validación de admisión

Función:

`validate_catalog_admission(proposal, review, definition)`

Valida conjuntamente:

- La estructura y el estado de la propuesta.
- La correspondencia entre la propuesta y la revisión.
- La aceptación de los cinco criterios de revisión.
- La identidad de la operación.
- La definición de parámetros y sus tipos.
- Las precondiciones.
- Los efectos.
- Los requisitos de autorización.
- Los criterios de verificación.
- Las referencias de implementación.
- La compatibilidad de la definición con el modelo `OperationDefinition`.

También comprueba que la operación no exista ya en el catálogo autoritativo.

La validación rechaza definiciones incompletas, incompatibilidades entre parámetros y tipos, pérdida de información operacional y referencias inconsistentes.

### 5.2 Preparación del candidato

Función:

`prepare_catalog_admission(proposal, review, definition)`

Después de validar los documentos:

1. Serializa canónicamente la propuesta, la revisión y la definición.
2. Conserva los documentos como una instantánea inmutable.
3. Calcula una huella SHA-256 del contenido conjunto.
4. Devuelve un `CatalogAdmissionCandidate`.

La huella identifica el contenido exacto que será sometido a aprobación.

### 5.3 Aprobación explícita

Función:

`approve_catalog_admission(candidate, approver, rationale)`

Genera un `CatalogAdmissionApproval` que contiene:

- La huella del candidato aprobado.
- La identidad del aprobador.
- El fundamento de la aprobación.

La aprobación queda vinculada al fingerprint del candidato. No constituye una aprobación genérica de cualquier versión posterior de la propuesta o definición.

### 5.4 Materialización de la operación

Función:

`materialize_approved_operation(candidate, approval)`

Comprueba:

- Que los objetos recibidos sean del tipo esperado.
- Que la aprobación corresponda al fingerprint del candidato.
- Que los documentos conservados sigan siendo válidos.
- Que el fingerprint recalculado coincida con el original.

Si las comprobaciones terminan correctamente, reconstruye y devuelve una instancia tipada de `OperationDefinition`.

La materialización no incorpora la operación al catálogo y no ejecuta su implementación.

### 5.5 Generación del fragmento de código

Función:

`render_approved_operation_source(candidate, approval)`

Materializa la operación aprobada y genera un fragmento Python determinista que representa una entrada para `OPERATION_CATALOG`.

El fragmento está destinado a revisión humana e incorporación manual.

**La función no modifica `OPERATION_CATALOG`, no escribe archivos y no realiza commits.**

### Alcance de Catalog Admission

La implementación cubre la validación, preparación, aprobación, materialización y generación del fragmento de código.

No implementa:

- Incorporación automática al catálogo.
- Persistencia de candidatos o aprobaciones.
- Un mecanismo de aprobación distribuido.
- Implementaciones ejecutables para las operaciones admitidas.
- Ejecución de las operaciones.
- Habilitación automática de capacidades.

La presencia de una `OperationDefinition` correctamente materializada tampoco demuestra que exista una implementación funcional asociada.

## 6. Flujo completo

El flujo conceptual y sus responsabilidades actuales son:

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
 Operational Proposal
        |
        v
 Revisión explícita
        |
        v
Propuesta aceptada
        |
        v
Validación de admisión
        |
        v
Catalog Admission Candidate
        |
        v
Aprobación explícita
        |
        v
Catalog Admission Approval
        |
        v
Materialización
        |
        v
 OperationDefinition
        |
        v
Generación de fragmento Python
        |
        v
Revisión e incorporación manual
        |
        v
Catálogo operativo
```

Las etapas hasta la generación del fragmento de código cuentan con implementación.

La incorporación final al catálogo sigue siendo manual y separada.

El descubrimiento técnico no determina por sí mismo qué funcionalidades tienen utilidad operativa. La interpretación semántica y la formulación de propuestas son actividades diferenciadas y deben conservar referencias trazables a la información que las fundamenta.

La revisión y la admisión tampoco sustituyen la implementación de una operación. Son controles sobre la definición y su incorporación al catálogo.

## 7. Exploradores técnicos

### 7.1 File System Explorer

**Estado: implementado y validado.**

Ubicación:

`discovery/filesystem/explorer/filesystem_explorer.py`

Implementación en Python.

El explorador inspecciona una o más raíces explícitas del sistema de archivos y genera un Technical Model.

Características implementadas:

- Recorrido recursivo.
- Profundidad máxima configurable.
- Identificación de archivos y directorios.
- Registro de rutas y nombres.
- Registro de extensiones para archivos.
- Registro de tamaños para archivos.
- Registro de fechas de modificación cuando están disponibles.
- Relaciones `contains` entre directorios y sus contenidos.
- Fuentes y evidencias asociadas a la información descubierta.
- Identificadores deterministas derivados de rutas normalizadas.
- Registro de incidencias de acceso sin interrumpir necesariamente toda la exploración.

La profundidad se interpreta de la siguiente manera:

| Profundidad | Alcance |
|---|---|
| `0` | Solo la raíz. |
| `1` | Raíz y elementos directos. |
| `2` | Incluye un nivel adicional de descendientes. |
| `None` | Recorrido sin límite de profundidad configurado. |

**Restricciones de seguridad y alcance:**

- No modifica archivos ni directorios.
- No crea ni elimina recursos.
- No lee el contenido de los archivos.
- No inspecciona permisos.
- No sigue enlaces simbólicos ni puntos de reanálisis.
- Rechaza raíces anidadas o solapadas para evitar duplicaciones y ambigüedades.
- Las raíces idénticas se procesan una sola vez.

Las incidencias se conservan separadamente del Technical Model y pueden serializarse mediante `issues_to_json()`.

#### Validación

Se implementaron 20 pruebas automatizadas que cubren:

- Descubrimiento de archivos y directorios.
- Atributos y evidencias.
- Relaciones `contains`.
- Límites de profundidad.
- Determinismo de identificadores.
- Múltiples raíces independientes.
- Rechazo de raíces anidadas.
- Eliminación de raíces duplicadas.
- Rutas inexistentes o inválidas.
- Manejo de enlaces simbólicos.
- Serialización de incidencias.
- Validación contra JSON Schema.

También se realizó una ejecución real sobre una estructura temporal de directorios y archivos. El resultado se serializó y validó contra el esquema JSON.

Resultado de esa ejecución:

| Métrica | Resultado |
|---|---:|
| Fuentes | 1 |
| Entidades | 6 |
| Relaciones | 5 |
| Incidencias | 0 |
| Tamaño del JSON exportado | 15.848 bytes |

La estructura descubierta contenía tres directorios y tres archivos. La exportación JSON fue generada correctamente y la validación contra JSON Schema terminó con resultado `VALID`.

### 7.2 PowerPoint Type Library Explorer

**Estado: implementado y ejecutado correctamente en el entorno de desarrollo.**

Ubicación:

`discovery/powerpoint/typelib-explorer/`

Tecnología: C# sobre .NET 9 para Windows.

El explorador inspecciona la Type Library de Microsoft PowerPoint mediante interfaces de Type Library/COM, sin iniciar PowerPoint ni conectarse a una instancia abierta de la aplicación.

El resultado generado y versionado en el repositorio se encuentra en:

`artifacts/domain-discovery/powerpoint-typelib/technical-model.json`

La ejecución reportada produjo:

- 338 entidades.
- 6528 miembros.
- 12 relaciones `implements`.
- Evidencia asociada a todas las relaciones detectadas.

El resultado fue validado contra el JSON Schema correspondiente. La compilación y la ejecución fueron verificadas.

**Alcance y limitaciones conocidas:**

- Las relaciones `implements` identificadas corresponden a interfaces implementadas por coclasses.
- La clasificación de herencia entre interfaces todavía está pendiente.
- La resolución exhaustiva de tipos externos todavía está pendiente.
- La inspección de la Type Library no equivale a descubrir ni ejecutar todas las operaciones posibles mediante COM Automation.
- La ruta de origen declarada en el modelo debe contrastarse con la ubicación real de la Type Library registrada; no debe asumirse que una ruta descriptiva hardcodeada es la ruta efectivamente resuelta.

Este explorador constituye una implementación concreta de descubrimiento de estructuras de interfaces y funcionalidades expuestas por una aplicación.

### 7.3 Word y PowerShell

**Estado: previstos; todavía no implementados.**

Sus mecanismos de descubrimiento se definirán al abordar cada dominio. No se presupone que deban utilizar el mismo mecanismo técnico que los exploradores existentes.

## 8. Modelos, esquemas y validaciones

Los modelos Python utilizan dataclasses inmutables (`frozen=True`) y validaciones en su construcción.

Entre las invariantes implementadas se encuentran:

- Campos obligatorios no vacíos.
- Tipos de datos esperados.
- Normalización de colecciones.
- Unicidad de identificadores.
- Validación de referencias internas cuando corresponde.
- Validación de valores escalares de atributos.
- Validación de evidencias contra las fuentes disponibles.
- Referencias estructuradas a miembros técnicos mediante entidad y miembro.

Los esquemas JSON utilizan JSON Schema Draft 2020-12.

La validación se distribuye entre ambos niveles:

- JSON Schema valida estructura, tipos y restricciones locales.
- Los modelos Python validan invariantes adicionales y relaciones internas.
- Los métodos `validate_against()` comprueban referencias entre modelos diferentes.

Dependencia principal:

```text
jsonschema>=4.18,<5
```

## 9. Estado de implementación

### Implementado

- Modelo técnico y serialización.
- Esquemas JSON del modelo técnico.
- Validaciones del modelo y de sus esquemas.
- Atributos técnicos escalares con evidencia.
- Referencias estructuradas a miembros técnicos.
- PowerPoint Type Library Explorer.
- File System Explorer de solo lectura.
- Ejecución real del explorador File System.
- Exportación y validación de un Technical Model JSON generado por el explorador.
- Modelo semántico con referencias técnicas y reglas de interpretación.
- Esquema JSON del Semantic Model.
- Validación cruzada entre Semantic Model y Technical Model.
- Semantic Model Builder para filesystem.
- Semantic Model Builder para PowerPoint.
- Pruebas automatizadas de los builders semánticos.
- Integración entre File System Explorer y Semantic Model Builder.
- Modelo operacional y esquema JSON de Operational Proposals.
- Validación cruzada de propuestas contra los modelos técnico y semántico.
- Operational Proposal Builder estructural, con una propuesta por SemanticAction.
- Validación automática de las propuestas generadas.
- Modelo de revisión explícita de Operational Proposals.
- Evaluación mediante cinco criterios operacionales.
- Validación de decisiones y resultados de revisión.
- Transiciones de estado mediante `apply_operational_proposal_review()`.
- Esquema JSON para Operational Proposal Reviews.
- Módulo `coordinator/catalog_admission.py`.
- Validación de candidatos para admisión al catálogo.
- Preparación de candidatos inmutables con fingerprint SHA-256.
- Aprobación explícita vinculada al fingerprint.
- Materialización de `OperationDefinition` a partir de candidatos aprobados.
- Generación determinista de fragmentos Python para incorporación manual.
- Pruebas unitarias de Catalog Admission.
- Prueba de integración entre Domain Discovery y Catalog Admission en el entorno local.

### Pendiente

- Pruebas automatizadas específicas del resultado del explorador PowerPoint.
- Completar la clasificación de herencia entre interfaces y la resolución de tipos externos.
- Exploradores de Word y PowerShell.
- Construcción semántica para dominios distintos de filesystem y PowerPoint.
- Generación de acciones semánticas adicionales para los dominios existentes.
- Persistencia de registros de revisión, candidatos y aprobaciones.
- Incorporación automática al catálogo, si posteriormente se decide implementarla.
- Implementaciones ejecutables para las operaciones propuestas y admitidas.
- Verificación de las operaciones mediante ejecuciones reales.
- Composición de varias SemanticActions en operaciones, si se justifica mediante un modelo de interpretación adecuado.
- Definición de precondiciones, efectos, autorizaciones y criterios de verificación respaldados por información suficiente.

## 10. Pruebas

### Pruebas de Catalog Admission

Desde la raíz del repositorio:

```powershell
python -m pytest -q tests/test_catalog_admission.py
```

### Prueba de integración Domain Discovery → Catalog Admission

Desde la raíz del repositorio:

```powershell
python -m pytest -q tools/domain-discovery/tests/integration/test_domain_discovery_catalog_admission.py
```

La prueba recorre la construcción de modelos, la generación y revisión de la propuesta, la preparación del candidato, la aprobación, la materialización de la definición y la generación del fragmento de código.

También comprueba que el catálogo no se modifica automáticamente y que la operación no queda incorporada por el solo hecho de completar la admisión.

La ejecución conjunta de las pruebas unitarias de Catalog Admission y la prueba de integración produjo:

| Grupo | Resultado |
|---|---:|
| Pruebas unitarias de Catalog Admission | 34 aprobadas |
| Prueba de integración | 1 aprobada |
| **Total** | **35 aprobadas** |

Este resultado corresponde exclusivamente a esos dos archivos de pruebas. No representa el resultado de la suite completa del repositorio.

### Suite Domain Discovery

Desde `tools/domain-discovery`, con el entorno Python y las dependencias instaladas:

```powershell
python -m pytest -v
```

También pueden ejecutarse suites específicas:

```powershell
python -m pytest tests/common -v
python -m pytest tests/discovery/filesystem -v
python -m pytest tests/builders/semantic/filesystem -v
python -m pytest tests/builders/semantic/powerpoint -v
python -m pytest tests/builders/operational -v
```

La última ejecución histórica documentada de la suite completa anterior a la incorporación de las pruebas de Catalog Admission fue:

| Resultado | Cantidad |
|---|---:|
| Tests aprobados | 132 |
| Subtests aprobados | 20 |

Ese resultado es una referencia histórica, no un resultado de la suite completa actual. Debe actualizarse cuando se ejecute nuevamente la suite completa.

Para comprobar diferencias:

```powershell
git diff --check
```

## 11. Próximas etapas

Las siguientes etapas deben priorizar la utilidad operacional y mantener la separación entre descubrimiento, definición, admisión e implementación.

1. Completar las pruebas pendientes del descubrimiento PowerPoint y precisar las limitaciones de la información técnica obtenida.
2. Revisar la definición operacional de las propuestas que surgen de las acciones semánticas existentes.
3. Determinar qué operaciones concretas justifican una implementación real.
4. Incorporar manualmente al catálogo las operaciones cuya definición e implementación hayan sido revisadas y aprobadas.
5. Implementar y verificar esas operaciones mediante pruebas concretas.
6. Ampliar el descubrimiento y la interpretación semántica a otros dominios cuando exista una necesidad operacional.

La composición de acciones y la generación de operaciones complejas no deben anticiparse sin una necesidad concreta y un modelo de interpretación que las respalde.

El objetivo es construir conocimiento técnico y semántico verificable que permita derivar operaciones útiles, reutilizables y controladas, sin confundir el descubrimiento de una funcionalidad con su disponibilidad real para ejecución.