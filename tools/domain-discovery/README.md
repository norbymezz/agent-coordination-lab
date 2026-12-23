# Domain Discovery

Herramienta para descubrir, describir y estructurar conocimiento sobre dominios técnicos y operativos que puedan utilizarse posteriormente en el sistema de coordinación de agentes.

El objetivo es construir representaciones verificables de las aplicaciones y los entornos, describir sus estructuras técnicas, interpretar su significado y formular propuestas de operaciones reutilizables. Esas propuestas pueden pasar por un proceso explícito de revisión y admisión al catálogo del coordinador.

Domain Discovery es una herramienta de descubrimiento y construcción de conocimiento. No ejecuta operaciones, no habilita automáticamente las funcionalidades descubiertas y no modifica por sí misma el catálogo operativo.

## 1. Objetivos y límites

Domain Discovery permite:

- Identificar aplicaciones, instalaciones, mecanismos disponibles y características del entorno.
- Identificar entidades, interfaces, métodos, parámetros, tipos y relaciones técnicas.
- Describir recursos y estructuras de dominios mediante modelos técnicos.
- Representar conceptos y acciones con significado dentro de un dominio.
- Formular propuestas de operaciones respaldadas por información técnica y semántica.
- Mantener evidencia y trazabilidad hacia las fuentes utilizadas.
- Revisar explícitamente las propuestas operacionales.
- Preparar y aprobar candidatos para su admisión al catálogo.
- Materializar definiciones tipadas y generar fragmentos de código para revisión e incorporación manual.
- Separar el conocimiento descubierto de las capacidades habilitadas en el coordinador.

El proceso distingue las siguientes etapas:

1. **Perfil de aplicación:** identificar la aplicación, su instalación y los mecanismos técnicos registrados o disponibles en el entorno.
2. **Descubrimiento técnico:** identificar funcionalidades, interfaces, entidades y recursos existentes.
3. **Modelado técnico:** representarlos mediante un Technical Model.
4. **Interpretación semántica:** construir un Semantic Model a partir de la información técnica.
5. **Formulación:** generar Operational Proposals.
6. **Revisión:** evaluar explícitamente la calidad y suficiencia de cada propuesta.
7. **Admisión:** preparar un candidato, aprobarlo expresamente y materializar una definición de operación.
8. **Incorporación:** revisar e incorporar manualmente el resultado al catálogo operativo.

Las etapas son independientes. La finalización de una no implica que las posteriores se hayan completado.

El Application Profile y el Technical Model representan información diferente:

- El Application Profile describe la identidad de una aplicación, una instalación concreta y sus características de compatibilidad con mecanismos técnicos.
- El Technical Model describe las estructuras, entidades y funcionalidades técnicas descubiertas dentro de un dominio.

La existencia de un mecanismo registrado no demuestra que esté disponible ni que funcione correctamente durante una ejecución.

La generación de modelos y propuestas no utiliza LLM. Los builders actuales realizan transformaciones estructurales y deterministas sobre información explícita de los modelos de entrada. No infieren propiedades operacionales que no estén respaldadas por esa información.

## 2. Arquitectura y organización

La estructura relevante es:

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
    │       │   │   ├── application_models.py
    │       │   │   ├── semantic_models.py
    │       │   │   └── operational_models.py
    │       │   └── schemas/
    │       │       ├── common.schema.json
    │       │       ├── technical-model.schema.json
    │       │       ├── application-profile.schema.json
    │       │       ├── semantic-model.schema.json
    │       │       ├── operational-proposal.schema.json
    │       │       └── operational-proposal-review.schema.json
    │       ├── discovery/
    │       │   ├── filesystem/
    │       │   │   └── explorer/
    │       │   │       └── filesystem_explorer.py
    │       │   └── powerpoint/
    │       │       ├── profile_explorer/
    │       │       │   └── powerpoint_profile_explorer.py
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

La estructura muestra los componentes relevantes, no todos los archivos auxiliares ni los directorios que podrían agregarse en el futuro.

### Responsabilidades

- `common`: modelos de datos, invariantes y esquemas compartidos.
- `discovery`: exploradores específicos de cada dominio y de cada tipo de información.
- `builders/semantic`: transformación de modelos técnicos en modelos semánticos.
- `builders/operational`: generación estructural de propuestas operacionales.
- `coordinator/catalog_admission.py`: validación y proceso explícito de admisión al catálogo.
- `tests`: pruebas unitarias y de integración.

Los exploradores de PowerPoint tienen responsabilidades diferentes:

- `profile_explorer`: obtiene información de la aplicación instalada, su entorno y los mecanismos técnicos registrados.
- `typelib-explorer`: inspecciona la Type Library para descubrir estructuras e interfaces técnicas.

El módulo de admisión está ubicado en el coordinador porque la admisión afecta al límite entre conocimiento descubierto y catálogo operativo. Domain Discovery produce y valida los documentos de conocimiento; el coordinador conserva la autoridad sobre la admisión de operaciones.

## 3. Modelos de conocimiento

El sistema utiliza modelos relacionados, pero conceptualmente diferenciados.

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

Una `SemanticAction` representa una candidata a operación semántica. No representa una acción elemental de interfaz ni un mecanismo concreto de ejecución.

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

Esta implementación modela la interpretación de una funcionalidad técnica. No implementa la operación de apertura ni demuestra que pueda ejecutarse desde el coordinador.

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

### 3.4 Application Profile

Describe una aplicación y una instalación concreta, junto con los mecanismos técnicos identificados en el entorno.

Es independiente del Technical Model. No representa las estructuras internas descubiertas mediante exploración técnica, sino información necesaria para identificar la aplicación y caracterizar el entorno en el que podrían utilizarse sus mecanismos.

Implementación:

`common/models/application_models.py`

Esquema:

`common/schemas/application-profile.schema.json`

El modelo está compuesto por:

- `ApplicationIdentity`: identidad de la aplicación, incluyendo identificador, nombre, fabricante y evidencias.
- `ApplicationInstallation`: instalación concreta, incluyendo identificador, versión, plataforma, arquitectura y datos opcionales de edición y ubicación.
- `ApplicationMechanism`: mecanismo técnico identificado y evidencias que respaldan su identificación.
- `ApplicationProfile`: perfil que reúne la identidad, instalación, mecanismos, fuentes, fecha de generación y versión del esquema.

Los modelos son dataclasses inmutables y validan sus invariantes, referencias y evidencias.

El perfil distingue conceptos que no deben confundirse:

- **Existencia:** la aplicación o el mecanismo están identificados.
- **Compatibilidad:** el mecanismo corresponde a la aplicación y al entorno documentados.
- **Disponibilidad:** el mecanismo puede utilizarse en el momento de una ejecución.
- **Funcionamiento:** el mecanismo permite completar correctamente una operación concreta.

El Application Profile documenta principalmente identidad, instalación y características de compatibilidad respaldadas por evidencias. No demuestra por sí mismo disponibilidad ni funcionamiento operacional.

La arquitectura de la instalación corresponde al ejecutable identificado. La arquitectura del sistema operativo y otras características del entorno pueden conservarse como evidencias independientes.

El modelo no depende de PowerPoint ni de un mecanismo particular. Puede representar perfiles de otras aplicaciones y distintos mecanismos técnicos sin modificar su estructura conceptual.

#### PowerPoint Profile Explorer

Ubicación:

`discovery/powerpoint/profile_explorer/powerpoint_profile_explorer.py`

El explorador obtiene un Application Profile de una instalación de Microsoft PowerPoint en Windows.

Inspecciona información del entorno, sin iniciar PowerPoint ni probar la ejecución de operaciones COM.

La exploración comprende:

- Identificación de PowerPoint mediante el registro COM.
- Resolución del CLSID y del ejecutable asociado.
- Obtención de metadatos del ejecutable, incluyendo fabricante y versión.
- Identificación de la arquitectura del ejecutable mediante inspección de su formato PE.
- Consulta del registro de Type Library y sus versiones y plataformas registradas.
- Obtención de información del sistema operativo.
- Construcción del Application Profile con fuentes y evidencias trazables.

La recolección del entorno está separada de la construcción del modelo para permitir pruebas con datos controlados, sin depender de una instalación real de PowerPoint.

Los datos que no pueden determinarse se mantienen como desconocidos. El explorador no infiere versiones, ediciones o arquitecturas que no estén respaldadas por información disponible.

La identificación de un mecanismo COM se basa en la configuración registrada de la aplicación. No implica que la activación COM esté disponible ni que una operación pueda ejecutarse correctamente.

**Alcance y limitaciones:**

- No inicia PowerPoint.
- No crea ni modifica presentaciones.
- No prueba operaciones COM.
- No determina disponibilidad operacional.
- No sustituye al PowerPoint Type Library Explorer.

El resultado es un perfil de aplicación y entorno, no un Technical Model.

#### Validación

Se implementaron pruebas automatizadas para los escenarios de registro COM presente y ausente, resolución del ejecutable, metadatos incompletos, registro de Type Library, plataformas registradas, arquitecturas PE y referencias de evidencia.

También se ejecutó el explorador sobre el entorno real de desarrollo.

El resultado identificó:

- Aplicación: `Microsoft PowerPoint`.
- Fabricante: `Microsoft Corporation`.
- Versión del ejecutable: `15.0.5579.1001`.
- Plataforma de instalación: `Windows`.
- Arquitectura del ejecutable: `x64`.
- Mecanismo COM registrado.
- Type Library registrada en versión `2.b`, con plataformas `win32` y `win64`.

La ejecución real terminó sin incidencias reportadas por el explorador.

La información del sistema operativo se conserva como evidencia independiente de la arquitectura del ejecutable y de las plataformas registradas para la Type Library.

La implementación y sus pruebas específicas fueron validadas localmente. La suite completa de Domain Discovery alcanzó posteriormente 235 tests aprobados y 29 subtests aprobados.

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

Catalog Admission establece un proceso explícito y verificable para convertir una propuesta operacional revisada en una definición de operación admitida.

La generación de propuestas no implica su incorporación automática al catálogo. La admisión requiere validación, preparación, aprobación explícita y materialización.

### 5.1. Componentes

- `coordinator/catalog_admission.py`
- `tests/test_catalog_admission.py`

### 5.2. Flujo de admisión

1. `validate_catalog_admission(proposal, review, definition)`

   Valida la coherencia entre la propuesta operacional, su revisión y la definición de operación candidata.

2. `prepare_catalog_admission(proposal, review, definition)`

   Prepara un `CatalogAdmissionCandidate` y calcula su fingerprint SHA-256.

   El fingerprint permite identificar el contenido exacto sometido a aprobación.

3. `approve_catalog_admission(candidate, approver, rationale)`

   Registra una aprobación explícita mediante `CatalogAdmissionApproval`, identificando al aprobador y la justificación.

4. `materialize_approved_operation(candidate, approval)`

   Materializa la definición de operación únicamente cuando existe una aprobación válida para el candidato correspondiente.

5. `render_approved_operation_source(candidate, approval)`

   Genera un fragmento de código Python correspondiente a la operación admitida.

### 5.3. Garantías y límites

El proceso permite distinguir:

- Una propuesta operacional.
- Una propuesta revisada.
- Un candidato preparado para admisión.
- Un candidato aprobado.
- Una definición de operación materializada.
- El código fuente generado para su incorporación.

El fingerprint SHA-256 vincula la aprobación con el contenido específico del candidato.

Catalog Admission no implementa:

- Incorporación automática al catálogo.
- Persistencia de candidatos o aprobaciones.
- Implementaciones ejecutables de las operaciones.
- Ejecución de operaciones.
- Habilitación automática de operaciones en el coordinador.

La incorporación efectiva al sistema continúa siendo una decisión explícita y separada.

## 6. Flujo completo de Domain Discovery

El flujo general separa el descubrimiento de información técnica, la interpretación semántica y la admisión operacional.

    Identificación de aplicación e instalación
                    |
                    v
             Application Profile
                    |
                    |
    Exploración de estructuras técnicas
                    |
                    v
              Technical Model
                    |
                    v
              Semantic Model
                    |
                    v
            Operational Proposal
                    |
                    v
              Revisión explícita
                    |
                    v
              Catalog Admission
                    |
                    v
          Materialización aprobada
                    |
                    v
         Generación de código fuente
                    |
                    v
       Revisión e incorporación manual

Application Profile y Technical Model representan información diferente y complementaria:

- Application Profile identifica la aplicación, su instalación, versión, plataforma, arquitectura y mecanismos registrados.
- Technical Model describe las estructuras técnicas descubiertas en un dominio.

Los exploradores pueden trabajar de manera independiente:

- PowerPoint Profile Explorer obtiene información del entorno y construye un Application Profile.
- PowerPoint Type Library Explorer inspecciona la Type Library y construye un Technical Model.

El Profile Explorer no reemplaza al Type Library Explorer ni genera por sí mismo un modelo técnico de las interfaces de la aplicación.

La construcción del Semantic Model interpreta las estructuras técnicas mediante conceptos, acciones, parámetros y relaciones respaldados por evidencia.

Operational Proposal Builder transforma las acciones semánticas en propuestas operacionales. No decide su admisión ni inventa propiedades operativas ausentes.

La revisión y Catalog Admission mantienen separadas la evaluación de una propuesta y su incorporación efectiva al catálogo.

## 7. Exploradores técnicos

### 7.1. File System Explorer

Ubicación:

    discovery/filesystem/explorer/filesystem_explorer.py

El explorador obtiene información estructural de un sistema de archivos y produce un Technical Model.

Capacidades:

- Recorrido recursivo de directorios.
- Control de profundidad.
- Identificación de archivos y directorios.
- Obtención de metadatos.
- Representación de relaciones `contains`.
- Generación de identificadores deterministas.
- Registro de fuentes y evidencias.
- Informe de problemas encontrados durante la exploración.

Restricciones:

- Operación de solo lectura.
- No inspecciona el contenido de los archivos.
- No sigue enlaces simbólicos.
- Respeta las raíces configuradas.
- Controla la relación entre raíces anidadas para evitar duplicaciones.

Resultado de una ejecución de referencia:

- 1 source.
- 6 entities.
- 5 relationships.
- 0 issues.
- JSON generado: 15.848 bytes.
- Validación del modelo: `VALID`.

El explorador descubre estructuras y relaciones técnicas. No genera automáticamente operaciones como abrir, copiar, mover o eliminar archivos.

### 7.2. PowerPoint Type Library Explorer

Ubicación:

    discovery/powerpoint/typelib-explorer/

Implementación en C# sobre .NET 9 para Windows.

Inspecciona la Type Library de PowerPoint y genera un Technical Model con información de interfaces, miembros, parámetros, tipos y relaciones técnicas.

Artefacto de referencia:

    artifacts/domain-discovery/powerpoint-typelib/technical-model.json

Resultado de referencia:

- 338 entities.
- 6.528 members.
- 12 relaciones `implements`.
- Fuentes y evidencias asociadas.
- Validación mediante JSON Schema.
- Compilación y ejecución verificadas.

Limitaciones conocidas:

- La resolución de herencia entre interfaces está pendiente de completarse.
- La resolución exhaustiva de tipos externos está pendiente.
- La información de una Type Library no equivale al descubrimiento de todas las operaciones COM posibles.
- Tampoco demuestra que las operaciones descubiertas puedan ejecutarse correctamente.
- Las rutas declaradas por la Type Library deben contrastarse con el registro real del entorno.

### 7.3. PowerPoint Profile Explorer

Ubicación:

    discovery/powerpoint/profile_explorer/

Implementación en Python para obtener un Application Profile de una instalación real de PowerPoint.

Inspecciona:

- Registro COM.
- ProgID y CLSID.
- Configuración `LocalServer32`.
- Resolución del ejecutable.
- Metadatos de versión y fabricante.
- Arquitectura PE del ejecutable.
- Registro de Type Library.
- Información del sistema operativo.

Construye un ApplicationProfile con fuentes y evidencias trazables.

El explorador separa la arquitectura del sistema operativo, la arquitectura del ejecutable y las plataformas registradas para la Type Library.

No inicia PowerPoint ni prueba la activación o ejecución de operaciones COM. La presencia de registros constituye evidencia de configuración, no de funcionamiento operativo.

Validación local:

- 47 pruebas específicas aprobadas.
- Suite completa de Domain Discovery: 235 pruebas aprobadas y 29 subtests aprobados.

La exploración real del entorno produjo un perfil sin issues, con información de instalación, registro COM, Type Library y sistema operativo.

### 7.4. Word y PowerShell

Los exploradores específicos para Word y PowerShell están previstos, pero todavía no implementados.

La arquitectura debe permitir incorporar nuevos dominios sin acoplar sus exploradores al coordinador.

Todavía no existe un contrato común `DiscoveryAdapter` implementado e integrado. Su diseño conceptual no debe confundirse con una capacidad disponible.

## 8. Modelos, esquemas y validaciones

Los modelos de Domain Discovery utilizan dataclasses inmutables y esquemas JSON Schema Draft 2020-12.

Modelos principales:

- Technical Model.
- Application Profile.
- Semantic Model.
- Operational Model.
- Review Model.

Las validaciones contemplan:

- Presencia y validez de campos obligatorios.
- Tipos de datos.
- Estructura y contenido de colecciones.
- Unicidad de identificadores.
- Integridad de referencias.
- Valores escalares compatibles con JSON.
- Trazabilidad de fuentes y evidencias.
- Coherencia entre modelos relacionados.

Application Profile dispone de modelos y esquema propios. Su identidad e información de instalación no se mezclan con las entidades y miembros técnicos del Technical Model.

Los modelos semánticos y operacionales incorporan validaciones cruzadas mediante operaciones como `validate_against`, que permiten comprobar referencias y correspondencias contra los modelos de origen.

La validación estructural mediante JSON Schema y la validación de relaciones entre modelos son controles complementarios.

Dependencia de validación:

    jsonschema>=4.18,<5

## 9. Estado de implementación

### Implementado

- Technical Model y JSON Schema.
- Validaciones estructurales y referencias de evidencia.
- Atributos técnicos con valores escalares.
- Referencias estructuradas a miembros y entidades.
- Application Profile, modelos y JSON Schema.
- Validaciones de identidad, instalación, mecanismos, fuentes y evidencias.
- File System Explorer.
- PowerPoint Type Library Explorer.
- PowerPoint Profile Explorer.
- Semantic Model y JSON Schema.
- Validaciones semánticas y cruzadas.
- File System Semantic Builder.
- PowerPoint Semantic Builder.
- Operational Model y JSON Schema.
- Operational Proposal Builder.
- Validación de propuestas operacionales contra modelos de origen.
- Review Model, criterios, esquema y transiciones.
- Catalog Admission: validación, preparación, fingerprint, aprobación, materialización y generación de código fuente.
- Pruebas unitarias y de integración de Catalog Admission.
- Pruebas específicas del PowerPoint Profile Explorer.

La última ejecución local de la suite completa de Domain Discovery registró:

    235 passed, 29 subtests passed

### Pendiente

- Completar la resolución de herencia entre interfaces del PowerPoint Type Library Explorer.
- Completar la resolución de tipos externos.
- Implementar exploradores para Word y PowerShell.
- Construir modelos semánticos para otros dominios.
- Incorporar nuevas acciones semánticas respaldadas por evidencia.
- Definir e implementar un contrato común DiscoveryAdapter.
- Integrar Application Profile con los exploradores técnicos cuando se establezca el contrato correspondiente.
- Incorporar persistencia de revisiones, candidatos y aprobaciones.
- Evaluar mecanismos de admisión automática opcional, sin habilitarlos por defecto.
- Implementar operaciones ejecutables y sus mecanismos de invocación.
- Incorporar pruebas reales de disponibilidad, ejecución y verificación de operaciones.
- Evaluar composición de SemanticActions cuando exista una necesidad funcional concreta.
- Completar los contratos operacionales con evidencias de precondiciones, efectos, autorizaciones y verificaciones.

El descubrimiento y la generación de propuestas no constituyen todavía un sistema de ejecución de operaciones.

## 10. Pruebas

### 10.1. Catalog Admission

Desde la raíz del repositorio:

    python -m pytest tests/test_catalog_admission.py -v

Para la prueba de integración correspondiente:

    python -m pytest tests/integration/test_catalog_admission.py -v

Los archivos específicos de Catalog Admission registraron:

- 34 pruebas unitarias aprobadas.
- 1 prueba de integración aprobada.

Total: 35 pruebas aprobadas.

### 10.2. Domain Discovery

Desde:

    D:\agent-coordination-lab\tools\domain-discovery

Ejecutar la suite completa:

    python -m pytest -v

Para ejecutar las pruebas mediante unittest:

    python -m unittest discover -s tests -t . -p "test*.py" -v

La opción `-t .` establece la raíz del proyecto como top-level directory y permite resolver correctamente los imports.

La última ejecución local de la suite completa registró:

    235 passed, 29 subtests passed in 1.14s

Esta cifra corresponde al estado local probado y no debe interpretarse como una verificación automática del estado publicado en GitHub.

### 10.3. Verificación de cambios

Desde la raíz del repositorio:

    git diff --check

Este control permite detectar errores de formato y espacios problemáticos en los cambios.

Las pruebas de modelos, exploradores, builders y validaciones deben mantenerse junto con las modificaciones de sus respectivos contratos.

La validación de una instalación real de PowerPoint comprueba la obtención de información del entorno y la construcción del perfil. No constituye una prueba de activación COM ni de ejecución de operaciones sobre PowerPoint.