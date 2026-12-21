# Local Interaction HTTP API

## 1. Propósito y alcance

Este documento especifica la interfaz HTTP local de `agent-coordination-lab`.

La API permite que clientes externos interactúen con el sistema de coordinación mediante HTTP y JSON. Su primer cliente previsto es `ghost_llm`, que proporciona la interfaz de voz y usuario.

La API actúa como adaptador de transporte. No implementa lógica de interpretación, planificación, autorización ni ejecución: delega esas responsabilidades en `InteractionApplication` y sus servicios.

La API es local y está destinada a una única instancia del servicio.

## 2. Alcance provisional de esta implementación

Esta implementación establece una primera interfaz funcional para integrar el sistema de coordinación con clientes externos, comenzando por `ghost_llm` y su interfaz de voz.

Algunas decisiones y simplificaciones responden al objetivo inmediato de validar esa integración. No constituyen necesariamente decisiones arquitectónicas definitivas ni limitan la evolución futura del sistema.

En particular, las limitaciones operativas descritas en este documento reflejan el alcance actual de la implementación. Su evolución deberá responder a requisitos concretos, preservando la separación de responsabilidades entre clientes, interfaz HTTP, aplicación de interacción y sistema de coordinación.

Las decisiones futuras deberán distinguir entre requisitos permanentes, soluciones provisionales y funcionalidades pendientes.

## 3. Arquitectura

La estructura de componentes es:

```text
External clients
       |
       | HTTP + JSON
       v
InteractionHTTPServer
       |
       v
Interaction HTTP Handler
       |
       v
InteractionApplication
       |
       v
ApplicationInteractionService
       |
       v
Coordinator
       |
       v
Specialized Agents
```

El servidor mantiene una única instancia de `InteractionApplication` durante su vida útil. Las solicitudes HTTP comparten esa instancia y, por tanto, el mismo estado de sesiones, solicitudes, aprobaciones y consentimientos.

El cierre del servidor cierra también la aplicación y el Coordinator.

### Política de cierre

El cierre utiliza una política de drenaje:

- Deja de aceptar nuevas solicitudes.
- Espera a que terminen los handlers HTTP activos.
- Espera a que terminen los workers activos del Coordinator.
- No solicita la cancelación automática de ejecuciones activas.
- No reescribe los estados de las ejecuciones por el solo hecho de cerrar el servidor.

El tiempo de cierre depende de la finalización de los trabajos activos y de sus mecanismos de espera y timeout.

## 4. Dirección y autenticación

Dirección predeterminada:

```text
http://127.0.0.1:8780
```

Prefijo de la API:

```text
/v1
```

El servidor valida que la dirección de escucha sea loopback. No admite direcciones de red externas ni nombres de host arbitrarios.

Al iniciar, el servidor utiliza el token definido mediante la variable de entorno:

```text
AGENT_COORDINATION_TOKEN
```

Si no se proporciona, genera un token aleatorio.

Todas las rutas, excepto `GET /health`, requieren autenticación Bearer:

```http
Authorization: Bearer <token>
```

Las solicitudes con contenido JSON deben utilizar:

```http
Content-Type: application/json
```

La comparación del token utiliza `secrets.compare_digest`.

El token habilita el acceso a la instancia local, pero no sustituye el control de ownership de sesiones y solicitudes.

## 5. Endpoints

### 5.1. Disponibilidad

| Método | Ruta | Respuesta |
|---|---|---|
| GET | `/health` | `200 OK` |

No requiere autenticación.

Respuesta:

```json
{
  "status": "ok"
}
```

### 5.2. Sesiones

| Método | Ruta | Función |
|---|---|---|
| POST | `/v1/sessions` | Crear sesión |
| GET | `/v1/sessions/{session_id}` | Consultar sesión |

Creación:

```http
POST /v1/sessions
```

Cuerpo:

```json
{}
```

Respuesta: `201 Created`.

Consulta:

```http
GET /v1/sessions/{session_id}
```

Respuesta: `200 OK`.

### 5.3. Solicitudes

| Método | Ruta | Función |
|---|---|---|
| POST | `/v1/sessions/{session_id}/requests` | Crear solicitud |
| GET | `/v1/sessions/{session_id}/requests/{request_id}` | Consultar solicitud |
| POST | `/v1/sessions/{session_id}/requests/{request_id}/responses` | Responder parámetros |

Creación:

```http
POST /v1/sessions/{session_id}/requests
```

Cuerpo:

```json
{
  "text": "Crear una presentación a partir de un archivo de texto."
}
```

Respuesta: `201 Created`.

Respuesta a una solicitud:

```http
POST /v1/sessions/{session_id}/requests/{request_id}/responses
```

Cuerpo:

```json
{
  "text": "input_path=\"source.txt\" output_path=\"result.pptx\""
}
```

Respuesta: `200 OK`.

### 5.4. Aprobación del plan

```http
POST /v1/sessions/{session_id}/requests/{request_id}/approval
```

Cuerpo:

```json
{}
```

Respuesta: `200 OK`.

La aprobación corresponde al plan vigente de la solicitud. El cliente no envía el plan, su revisión ni su digest.

La respuesta incluye:

- `request_id`
- `plan_id`
- `approved_revision`
- `digest`
- `approved_at`
- `status`

La aprobación del plan no inicia la ejecución. Son operaciones independientes.

### 5.5. Rechazo del plan

```http
POST /v1/sessions/{session_id}/requests/{request_id}/rejection
```

Cuerpo:

```json
{}
```

Respuesta: `200 OK`, con el DTO actualizado de la solicitud.

La respuesta incluye:
- status: rejected
- error_code: plan_rejected

El rechazo requiere que la solicitud pertenezca a la sesión indicada y se encuentre en estado awaiting_approval.

Si existía una aprobación registrada, esta se revoca.

El rechazo no inicia ni cancela una ejecución. Es una operación diferente de la cancelación de una ejecución activa.

### 5.6. Ejecución

Inicio:

```http
POST /v1/sessions/{session_id}/requests/{request_id}/execution
```

Cuerpo:

```json
{}
```

Respuesta aceptada: `202 Accepted`.

```json
{
  "request_id": "uuid",
  "run_id": "uuid",
  "status": "executing"
}
```

Si la ejecución no puede iniciarse por un conflicto de estado, aprobación o condiciones internas, se devuelve un error `409 Conflict`.

Consulta:

```http
GET /v1/sessions/{session_id}/requests/{request_id}/execution
```

Respuesta: `200 OK`.

Esta operación actualiza el estado de la solicitud a partir del estado real de la ejecución administrada por el Coordinator y agrega el objeto `execution` a la respuesta.

`execution` contiene:
- Identificador y ciclo de vida del run, resultado administrativo, código de fallo y marcas temporales.
- Estado del registro de ejecución.
- `operation_results`: estado, datos, evidencia y error de cada operación del plan.
- `verification_results`: resultado y evidencia de la verificación independiente.
- `events`: eventos registrados, con secuencia, timestamp, operación y datos.

La consulta también admite ejecuciones que ya alcanzaron un estado terminal, para que el cliente pueda recuperar sus resultados después de la finalización. No permite consultar ejecuciones de otra sesión.

### 5.7. Cancelación

```http
POST /v1/sessions/{session_id}/requests/{request_id}/execution/cancellation
```

Cuerpo:

```json
{}
```

Respuesta aceptada: `202 Accepted`.

```json
{
  "request_id": "uuid",
  "run_id": "uuid",
  "cancellation": "accepted"
}
```

`202 Accepted` significa que la solicitud de cancelación fue aceptada. No significa que la ejecución ya haya terminado.

El cliente debe consultar el endpoint de ejecución para conocer el estado definitivo.

Si la cancelación no puede aceptarse, se devuelve `409 Conflict`.

La cancelación se delega al Coordinator. La API no implementa una política de cancelación independiente.

### 5.8. Consentimientos

Consulta de consentimientos pendientes:

```http
GET /v1/sessions/{session_id}/consents
```

Respuesta: `200 OK`.

La respuesta contiene los consentimientos pendientes pertenecientes a esa sesión.

Cada consentimiento incluye:

- `consent_request_id`
- `run_id`
- `plan_operation_id`
- `operation_id`
- `requirement_id`
- `requirement_description`
- `effects`

Cada efecto describe:

- `description`
- `scope`
- `persistence`
- `reversibility`

Respuesta a un consentimiento:

```http
POST /v1/sessions/{session_id}/consents/{consent_request_id}/response
```

Cuerpo:

```json
{
  "decision": "approved"
}
```

Las decisiones admitidas son `approved` y `denied`.

Respuesta: `200 OK`.

Solo la sesión propietaria puede consultar y responder sus consentimientos.

## 6. Modelos JSON

### 6.1. Sesión

```json
{
  "session_id": "uuid",
  "created_at": "ISO-8601",
  "last_activity_at": "ISO-8601",
  "current_request_id": null
}
```

La colección interna de solicitudes de la sesión no se expone.

### 6.2. Solicitud

```json
{
  "request_id": "uuid",
  "session_id": "uuid",
  "original_text": "Solicitud original",
  "responses": [],
  "status": "awaiting_approval",
  "question": null,
  "missing_parameters": [],
  "interpretation": {
    "operation_id": "create_powerpoint_from_text_file",
    "parameters": {
      "output_path": "D:/output/result.pptx"
    }
  },
  "resolution_context": {
    "requirements": [],
    "resolved_information": [],
    "candidates": [],
    "selections": [],
    "attempts": []
  },
  "plan": {
    "plan_id": "plan-id",
    "operations": [
      {
        "id": "operation-id",
        "operation": "operation-name",
        "parameters": {}
      }
    ]
  },
  "run_id": null,
  "error_code": null,
  "created_at": "ISO-8601",
  "updated_at": "ISO-8601"
}
```

`interpretation` expone la interpretación registrada para la solicitud:
- `operation_id`: identificador de la operación o objetivo reconocido, o `null`.
- `parameters`: parámetros extraídos explícitamente del texto original y las respuestas acumuladas.

`resolution_context` expone la evidencia acumulada por el mecanismo de resolución de información:
- `requirements`: requisitos declarados, con identificador, descripción, tipo, restricciones y obligatoriedad.
- `resolved_information`: valores resueltos y, cuando existe, la referencia tipada al recurso que los originó.
- `candidates`: recursos candidatos considerados.
- `selections`: candidatos seleccionados.
- `attempts`: resultados y mensajes de los intentos de resolución.

La API no agrega una inferencia de procedencia. Los clientes pueden comparar los parámetros explícitos con los valores resueltos y consultar las referencias disponibles. Si la evidencia no permite determinar el origen de un valor, deben presentarlo como no determinado.

Estos campos son informativos y de solo lectura. No permiten modificar el contexto, seleccionar recursos arbitrarios ni alterar el plan.

`plan_description` es una proyección informativa independiente de `plan`.
Es `null` cuando todavía no existe un plan. Cuando existe, contiene un
objeto con `operations`, una entrada por operación, en el mismo orden
del plan.

Cada entrada contiene:
- `operation`: identificador de la operación del catálogo.
- `description`: descripción semántica.
- `parameters`: parámetros definidos en el catálogo, con `name`,
  `data_type`, `required` y `description`.

Esta información no modifica el plan canónico ni forma parte de su
aprobación o digest.

`plan` puede ser `null` cuando todavía no existe un plan.

Las operaciones conservan su orden. Los parámetros se transmiten como valores JSON.

## 7. Estados de las solicitudes

Estados activos:

- `received`
- `awaiting_parameters`
- `awaiting_approval`
- `executing`

Estados terminales:

- `completed`
- `failed`
- `cancelled`
- `rejected`

El servicio de interacción administra las transiciones. La API no permite que el cliente establezca directamente el estado de una solicitud.

La secuencia habitual es:

```text
received
    |
    v
awaiting_parameters
    |
    v
awaiting_approval
    |
    | aprobación explícita
    v
awaiting_approval
    |
    | inicio de ejecución
    v
executing
    |
    +----> completed
    |
    +----> failed
    |
    +----> cancelled
```

Una solicitud también puede terminar en `rejected` durante su procesamiento.

La aprobación del plan y el consentimiento para efectos externos son mecanismos distintos. La autorización técnica de una operación continúa bajo responsabilidad del sistema de coordinación y sus políticas.

## 8. Errores HTTP

Los errores utilizan una estructura JSON común:

```json
{
  "error": {
    "code": "request_not_found",
    "message": "The requested resource does not exist.",
    "details": null
  }
}
```

Códigos utilizados:

| HTTP | Significado |
|---|---|
| 400 | Cuerpo JSON o parámetros inválidos |
| 401 | Token ausente o inválido |
| 403 | Acceso denegado por ownership |
| 404 | Ruta o recurso inexistente |
| 409 | Conflicto de estado u operación |
| 500 | Error interno |
| 501 | Método no implementado (HEAD, OPTIONS) |

Los errores internos no exponen trazas ni detalles de implementación.

Las rutas desconocidas devuelven `404` antes de validar el cuerpo de la solicitud.

Los conflictos de estado y operación se representan mediante `409`. No se utiliza actualmente `422`.

Los métodos admitidos por la API son GET y POST.

PUT, PATCH y DELETE responden `405 Method Not Allowed`. HEAD y OPTIONS no están implementados explícitamente y reciben `501 Not Implemented` del servidor HTTP base.

## 9. Ownership y seguridad

La autenticación y el ownership son controles diferentes.

- El token Bearer autoriza el acceso a la instancia local.
- Cada solicitud pertenece a una sesión.
- Las rutas que contienen `session_id` verifican que la solicitud pertenezca a esa sesión.
- Una sesión no puede consultar ni operar sobre solicitudes pertenecientes a otra sesión.
- Los consentimientos solo pueden responderse desde su sesión propietaria.

El servidor escucha exclusivamente en loopback.

El cuerpo de una solicitud tiene un tamaño máximo de 1 MiB. Se exige JSON UTF-8 y un objeto JSON como raíz.

## 10. Limitaciones actuales

La implementación actual tiene las siguientes limitaciones:

- El estado se mantiene en memoria.
- No existe persistencia de sesiones, solicitudes, aprobaciones ni consentimientos.
- Un reinicio del proceso pierde el estado administrado por la instancia.
- No existe recuperación de ejecuciones después de un reinicio.
- El servicio está diseñado para una única instancia local.
- No implementa administración de usuarios ni roles.
- No expone una interfaz de administración remota.
- El cliente debe consultar el estado de las ejecuciones asíncronas.
- El cierre por drenaje puede esperar a que terminen los trabajos activos.

Estas limitaciones forman parte del alcance actual y no deben interpretarse como funcionalidades implementadas.

## 11. Relación con otros documentos

- `README.md`: propósito general y uso del proyecto.
- `architecture.md`: arquitectura conceptual y responsabilidades.
- `coordinator-e5.md`: evolución de la coordinación y ejecución.
- `local-http-api.md`: contrato de la interfaz HTTP local.

Este documento describe el comportamiento de la implementación HTTP verificada mediante las pruebas del proyecto. Cualquier modificación del contrato deberá actualizar también sus pruebas y esta especificación.