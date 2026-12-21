# Resolución de archivos locales

## Propósito

La aplicación de interacción dispone de una capacidad inicial de descubrimiento de archivos locales. Su responsabilidad es localizar recursos que satisfagan requisitos de información declarados por un objetivo y devolver referencias estructuradas para que el coordinador pueda continuar la resolución.

La capacidad es de solo lectura. No crea, modifica, mueve ni elimina archivos.

## Directorios habilitados

La búsqueda se limita a los directorios configurados explícitamente. El servidor HTTP recibe esa configuración mediante la variable de entorno:

```powershell
$env:FILESYSTEM_ALLOWED_ROOTS = "D:\Proyectos;D:\Documentos"
python run_http_server.py
```

En Windows, los directorios se separan con punto y coma. En otros sistemas se utiliza el separador de rutas propio de la plataforma.

Cada directorio configurado debe existir y ser un directorio cuando se inicia la aplicación. Las subcarpetas que el proceso no pueda recorrer pueden quedar fuera de los resultados. Si la variable está vacía, la búsqueda no recorre el sistema de archivos y la aplicación no activa el `InformationResolver` de archivos. En ese caso conserva el flujo anterior de solicitud de parámetros, para que el usuario pueda proporcionar explícitamente la ruta. No se habilita implícitamente el disco completo ni el directorio personal.

También se puede proporcionar la configuración directamente al construir `CoordinatorApplicationConfig` mediante `filesystem_allowed_roots`.

## Comportamiento de búsqueda

`FileSystemResourceProvider` admite requisitos de tipo `file` y filtros declarativos:

- `extensions`: extensiones admitidas, por ejemplo `(".txt",)`.
- `name_contains`: texto contenido en el nombre.
- `name_pattern`: patrón glob aplicado al nombre.
- `relative_path_contains`: texto contenido en la ruta relativa al directorio habilitado.
- `recursive`: permite o impide recorrer subdirectorios.

La búsqueda es determinista: ordena directorios y nombres de archivo. Tiene límites configurables de profundidad y cantidad de resultados. No sigue enlaces simbólicos de archivos ni de directorios.

Los resultados se representan mediante `ResourceReference` de tipo `file`. El identificador contiene la ruta absoluta resuelta y los metadatos conservan nombre, extensión, directorio habilitado, ruta relativa, tamaño y fecha de modificación.

## Resolución

`FileSystemInformationResolver` implementa `InformationResolver`:

- Un único resultado satisface el requisito.
- Varios resultados producen estado `ambiguous` y candidatos seleccionables.
- Ningún resultado produce estado `unavailable`.
- Una selección posterior se valida contra los candidatos conservados en el contexto de la solicitud.

El resolver no interpreta lenguaje natural, no construye planes y no solicita aprobación. Los filtros deben llegar declarados en `InformationRequirement.constraints`.

La aplicación conecta esta capacidad con el objetivo inicial de creación de diapositivas y enlaza el archivo resuelto con el parámetro de entrada de la operación de extracción. Si el usuario proporciona explícitamente `input_path`, ese valor se conserva y no se ejecuta la búsqueda. Esta declaración de objetivo es configuración de composición; el proveedor y el resolver de archivos son independientes del objetivo.

## Límites de esta etapa

- Solo se buscan archivos de texto `.txt` para el objetivo inicial.
- La búsqueda por nombre y ubicación está disponible como filtro declarativo, pero la interpretación de esas expresiones desde el lenguaje del usuario todavía no está implementada.
- Los directorios habilitados son configuración estática de la instancia; no existe descubrimiento ni concesión dinámica de acceso.
- No se inspecciona el contenido de los archivos durante la búsqueda.
- No se implementa todavía selección de directorio de salida ni generación automática de nombres.
- PowerShell permanece fuera de esta capacidad y constituye un dominio independiente.

## Verificación

Las pruebas automatizadas cubren filtros, aislamiento respecto de directorios no habilitados, resultados únicos y ambiguos, ausencia de resultados, conexión del resolver cuando hay directorios configurados y conservación del flujo anterior cuando no los hay. La ejecución de esas pruebas en el entorno Windows del proyecto queda pendiente de validación local.
