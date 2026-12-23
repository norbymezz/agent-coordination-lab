# Domain Discovery

Herramienta para descubrir, describir y estructurar conocimiento sobre dominios técnicos y operativos que puedan utilizarse posteriormente en el sistema de coordinación de agentes.

El objetivo es construir representaciones verificables de las funcionalidades disponibles en aplicaciones y entornos, interpretar su significado y formular propuestas de operaciones reutilizables.

Domain Discovery es una herramienta de descubrimiento y construcción de conocimiento. No ejecuta operaciones del catálogo ni habilita automáticamente las funcionalidades descubiertas.

## 1. Objetivos y límites

Domain Discovery permite:

- Identificar entidades, interfaces, métodos, parámetros, tipos y relaciones técnicas.
- Describir recursos y estructuras de dominios mediante modelos técnicos.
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

Las definiciones de los modelos técnicos, semánticos y operacionales están separadas. Existe una primera implementación de construcción automática del Semantic Model para filesystem y un builder estructural que genera una Operational Proposal a partir de cada SemanticAction. La generación de propuestas no utiliza LLM ni infiere propiedades operacionales que no estén representadas en los modelos semánticos.

## 2. Arquitectura y organización actual

La estructura relevante de Domain Discovery es:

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
│       ├── operational-proposal.schema.json
│       ├── operational-proposal.schema.json
│       └── operational-proposal-review.schema.json
├── discovery/
│   ├── filesystem/
│   │   └── explorer/
│   │       └── filesystem_explorer.py
│   ├── powerpoint/
│   │   └── typelib-explorer/
│   │       ├── TypelibExplorer.csproj
│   │       └── Program.cs
│   ├── word/
│   └── powershell/
├── builders/
│   ├── semantic/
│   │   └── filesystem/
│   │       └── filesystem_semantic_builder.py
│   └── operational/
│       └── operational_proposal_builder.py
├── tests/
│   ├── common/
│   │   ├── test_domain_models.py
│   │   ├── test_semantic_models.py
│   │   ├── test_operational_models.py
│   │   └── test_schema_validation.py
│   ├── discovery/
│   │   └── filesystem/
│   │       └── test_filesystem_explorer.py
│   └── builders/
│       ├── semantic/
│       │   └── filesystem/
│       │       └── test_filesystem_semantic_builder.py
│       └── operational/
│           └── test_operational_proposal_builder.py
├── README.md
└── requirements.txt
```

Esta estructura representa los componentes relevantes de la implementación actual, no todos los dominios o directorios que podrían incorporarse posteriormente.

### common

Contiene los modelos de datos compartidos y los esquemas JSON que validan sus representaciones serializadas.

### discovery

Contiene exploradores técnicos específicos de cada dominio. Cada explorador produce información estructurada conforme al Technical Model.

Actualmente existen implementaciones para:

- File System.
- PowerPoint Type Library.

Word y PowerShell son dominios previstos, todavía sin exploradores implementados.

### Builders

Los builders transforman modelos técnicos en representaciones de nivel superior.

Actualmente existen:

- `builders/semantic/filesystem/filesystem_semantic_builder.py`: construye un Semantic Model a partir de un Technical Model filesystem.
- `builders/operational/operational_proposal_builder.py`: construye una Operational Proposal a partir de una Semantic Action.

El Operational Proposal Builder realiza una transformación estructural y determinista. No utiliza LLM, no combina acciones semánticas y no infiere propiedades operacionales que no estén representadas en los modelos de entrada.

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

Implementación: `common/models/domain_models.py`

Esquemas:

- `common/schemas/common.schema.json`
- `common/schemas/technical-model.schema.json`

Los modelos utilizan dataclasses inmutables y validaciones de sus invariantes.

Los atributos técnicos representan valores escalares compatibles con JSON: cadenas, números finitos, booleanos o valores nulos. No representan estructuras arbitrarias de listas u objetos.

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

Implementación: `common/models/semantic_models.py`

Esquema: `common/schemas/semantic-model.schema.json`

El modelo permite validar su correspondencia con un Technical Model mediante `validate_against()`. Esta validación comprueba las referencias técnicas, las reglas de interpretación, las evidencias y la consistencia de las relaciones.

#### Semantic Model Builder

Existe una primera implementación para el dominio filesystem:

`builders/semantic/filesystem/filesystem_semantic_builder.py`

La función `build_filesystem_semantic_model()` recibe un `TechnicalModel` y genera un `SemanticModel`.

Actualmente interpreta:

- Entidades técnicas `directory` como conceptos `Directory`.
- Entidades técnicas `file` como conceptos `File`.
- Relaciones técnicas `contains` como relaciones semánticas entre directorios y archivos o entre directorios.

Las interpretaciones conservan referencias a las entidades y relaciones técnicas que las fundamentan, junto con referencias a reglas de interpretación y evidencias.

El builder no genera acciones ni propuestas operativas, no modifica el Technical Model y no incorpora operaciones al catálogo del coordinador.

Su alcance está limitado a las estructuras filesystem soportadas. Los tipos de entidades y relaciones no reconocidos producen errores explícitos.

La construcción semántica para otros dominios y la generación de acciones semánticas siguen pendientes.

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

Los estados de revisión definidos son:

| Estado | Significado |
|---|---|
| `proposed` | Propuesta generada, pendiente de revisión. |
| `rejected` | Propuesta rechazada durante la revisión explícita. |
| `accepted_for_catalog_review` | Propuesta aceptada como candidata a evaluación para el catálogo. |

La aceptación no significa que la operación esté incorporada al catálogo, habilitada ni que pueda ejecutarse.

La generación de propuestas está implementada mediante un builder estructural. La revisión explícita está implementada; la incorporación de las propuestas al catálogo del coordinador sigue pendiente

#### Operational Proposal Builder

Existe una primera implementación de generación automática de propuestas:

`builders/operational/operational_proposal_builder.py`

Su función pública es:

`build_operational_proposal(technical_model, semantic_model, action_id)`

Cada SemanticAction produce una única OperationalProposal.

La transformación:

- Valida el Semantic Model contra el Technical Model.
- Copia nombre y descripción de la acción.
- Copia sus parámetros y evidencias.
- Conserva las referencias a entidades y miembros técnicos.
- Conserva la referencia a la SemanticAction de origen.
- Genera identificadores deterministas.
- Inicializa el estado como `proposed`.
- Valida la propuesta resultante contra ambos modelos.

No combina varias SemanticActions en una propuesta. Tampoco infiere precondiciones, efectos, requisitos de autorización ni criterios de verificación. Esos campos permanecen vacíos y requieren definición y revisión posteriores.

La generación no utiliza LLM: es una transformación estructural basada exclusivamente en información existente y validada.

### Validación de Operational Proposals

El modelo implementa:

`OperationalProposal.validate_against(technical_model, semantic_model)`

Este método realiza una validación cruzada entre la propuesta, el Technical Model y el Semantic Model.

Comprueba:

- Existencia de las acciones semánticas referenciadas.
- Existencia y correspondencia de las entidades técnicas respaldadas por esas acciones.
- Existencia y correspondencia de los miembros técnicos.
- Ausencia de referencias ambiguas a miembros técnicos.
- Existencia de los parámetros en las acciones semánticas referenciadas.
- Consistencia de las definiciones de parámetros, incluyendo tipos, obligatoriedad y valores predeterminados.
- Existencia de las fuentes de evidencia referenciadas.

La validación también comprueba previamente la consistencia del Semantic Model respecto del Technical Model.

Esta validación verifica referencias e invariantes entre modelos. No convierte la propuesta en una operación ejecutable.

Las precondiciones, los efectos, los requisitos de autorización y los criterios de verificación siguen siendo descripciones sujetas a revisión. Todavía no constituyen contratos ejecutables.

### Explicit Operational Proposal Review

La revisión explícita evalúa si una Operational Proposal define una operación funcional suficientemente clara, trazable y verificable como para ser considerada candidata a evaluación para el catálogo.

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

La función `apply_operational_proposal_review()` valida la propuesta contra los modelos técnico y semántico, comprueba la correspondencia entre propuesta y revisión y devuelve la propuesta con su nuevo estado junto con el registro de revisión.

Las transiciones posibles son:

| Decisión | Estado resultante |
|---|---|
| `accepted` | `accepted_for_catalog_review` |
| `rejected` | `rejected` |

Solo pueden revisarse propuestas en estado `proposed`.

La revisión no completa ni infiere precondiciones, efectos, autorizaciones o criterios de verificación faltantes. La insuficiencia de información se registra mediante los resultados y observaciones de la revisión, sin alterar esos campos originales.

La función devuelve ambos objetos en memoria. No implementa persistencia ni transacciones sobre una base de datos.

La aceptación constituye únicamente un resultado favorable de esta etapa de revisión. La incorporación al catálogo sigue siendo un procedimiento independiente y explícito.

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

El descubrimiento técnico no determina por sí mismo qué funcionalidades tienen utilidad operativa.

La interpretación semántica y la formulación de propuestas son actividades diferenciadas y deben conservar referencias trazables a la información técnica que las fundamenta.

La primera transformación implementada es la construcción del Semantic Model filesystem a partir del Technical Model generado por el File System Explorer.

Esta transformación está encapsulada en un builder independiente del mecanismo de descubrimiento. No implica que todos los dominios dispongan ya de interpretación semántica automática.

## 5. Exploradores técnicos

### 5.1 File System Explorer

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

Todas las pruebas fueron aprobadas.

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

### 5.2 PowerPoint Type Library Explorer

**Estado: implementado y ejecutado correctamente en el entorno de desarrollo.**

Ubicación:

`discovery/powerpoint/typelib-explorer/`

Tecnología: C# sobre .NET 9 para Windows.

El explorador inspecciona la Type Library de Microsoft PowerPoint mediante interfaces de Type Library/COM, sin iniciar PowerPoint ni conectarse a una instancia abierta de la aplicación.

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

Este explorador constituye una implementación concreta de descubrimiento de estructuras de interfaces y funcionalidades expuestas por una aplicación.

### 5.3 Word y PowerShell

**Estado: previstos; todavía no implementados.**

Sus mecanismos de descubrimiento se definirán al abordar cada dominio. No se presupone que deban utilizar el mismo mecanismo técnico que los exploradores existentes.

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
- Validación de valores escalares de atributos.
- Validación de evidencias contra las fuentes disponibles.

Los esquemas JSON utilizan JSON Schema Draft 2020-12.

La validación se distribuye entre ambos niveles:

- JSON Schema valida estructura, tipos y restricciones locales.
- Los modelos Python validan invariantes adicionales y relaciones internas.

Dependencia principal:

```text
jsonschema>=4.18,<5
```

La validación cruzada entre modelos se realiza mediante los métodos `validate_against()`.

En particular:

- `SemanticModel.validate_against(technical_model)` verifica las referencias técnicas, reglas de interpretación, evidencias y consistencia de las relaciones semánticas.
- `OperationalProposal.validate_against(technical_model, semantic_model)` verifica la correspondencia de la propuesta con los modelos técnico y semántico, incluyendo referencias, parámetros y evidencias.

Estas validaciones complementan JSON Schema. Las restricciones que involucran referencias entre modelos diferentes se comprueban en Python y no se intentan representar como restricciones estructurales del schema.

## 8. Estado de implementación y pruebas

### Implementado

- Modelo técnico y serialización.
- Esquemas JSON del modelo técnico.
- Validaciones del modelo y de sus esquemas.
- Atributos técnicos escalares con evidencia.
- PowerPoint Type Library Explorer.
- File System Explorer de solo lectura.
- Pruebas automatizadas del explorador File System.
- Ejecución real del explorador File System.
- Exportación y validación de un Technical Model JSON generado por el explorador.
- Modelo semántico con referencias técnicas y reglas de interpretación.
- Esquema JSON del Semantic Model.
- Validación cruzada entre Semantic Model y Technical Model.
- Semantic Model Builder para filesystem.
- Pruebas automatizadas del Semantic Model Builder.
- Integración verificada entre File System Explorer y Semantic Model Builder.
- Modelo operacional y esquema JSON de Operational Proposals.
- Validación cruzada de Operational Proposals contra los modelos técnico y semántico.
- Validación de referencias técnicas y semánticas, miembros, parámetros y fuentes de evidencia.
- Pruebas automatizadas de los modelos operacionales y sus validaciones.
- Operational Proposal Builder estructural, con una propuesta por SemanticAction.
- Validación automática de las propuestas generadas contra los modelos técnico y semántico.
- Pruebas automatizadas del Operational Proposal Builder.
- Modelo de revisión explícita de Operational Proposals.
- Evaluación mediante cinco criterios operacionales.
- Validación de decisiones y resultados de revisión.
- Transiciones de estado de propuestas mediante `apply_operational_proposal_review()`.
- Esquema JSON para Operational Proposal Reviews.
- Pruebas positivas y negativas de los modelos y esquemas de revisión.

### Pendiente

- Pruebas automatizadas específicas del resultado del explorador PowerPoint.
- Completar la clasificación de herencia entre interfaces y la resolución de tipos externos.
- Exploradores de Word y PowerShell.
- Procedimiento explícito de incorporación de propuestas aceptadas al catálogo.
- Construcción semántica para dominios distintos de filesystem.
- Persistencia de registros de revisión.
- Procedimiento explícito de incorporación de propuestas aceptadas al catálogo.
- Composición de varias SemanticActions en operaciones, si se justifica mediante un modelo de interpretación adecuado.
- Definición de precondiciones, efectos, autorizaciones y criterios de verificación respaldados por información suficiente.

### Resultados de pruebas

Última ejecución de la suite completa:

| Resultado | Cantidad |
|---|---:|
| Tests aprobados | 132 |
| Subtests aprobados | 20 |

Comando ejecutado:

`python -m pytest -v`

Resultado: 132 tests aprobados y 20 subtests aprobados, sin errores de colección ni ejecución.

La suite incluye pruebas de modelos y esquemas comunes, validaciones semánticas y operacionales, exploración filesystem y construcción del Semantic Model filesystem.

La suite completa no incluye pruebas automatizadas específicas del explorador PowerPoint.

## 9. Ejecución de pruebas

Desde `tools/domain-discovery`, con el entorno Python y las dependencias instaladas:

```powershell
python -m pytest -v
python -m pytest tests/builders/semantic/filesystem -v
python -m pytest tests/builders/operational -v
```

La suite completa incluye los modelos comunes, los exploradores y los builders.

Para ejecutar una suite específica:

```powershell
python -m pytest tests/common -v
python -m pytest tests/discovery/filesystem -v
python -m pytest tests/builders/semantic/filesystem -v
```

Verificación de diferencias:

```powershell
git diff --check
```

## 10. Próximas etapas

La siguiente etapa es la generación de Operational Proposals a partir del conocimiento técnico y semántico disponible.

La secuencia prevista es:

1. Definir los criterios de generación de propuestas operativas.
2. Construir una primera implementación para un dominio concreto.
3. Mantener trazabilidad hacia los modelos técnicos y semánticos.
4. Validar las propuestas mediante las validaciones cruzadas existentes.
5. Establecer el procedimiento de revisión explícita e incorporación al catálogo.

La construcción semántica para otros dominios se abordará cuando exista una necesidad concreta.
