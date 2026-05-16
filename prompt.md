Crea una TUI (Terminal User Interface) para gestionar pendientes con estas características:

- Stack Tecnológico: Python + Textual + SQLite
- Pendiente: id autogenerado, descripción, tipo, fecha_creación, estado (pendiente, en progreso, terminado), fecha_modificación, fecha_vencimiento (opcional)
- Opciones:
  - Dashboard resumen de pendientes
  - Crear Pendiente
  - Modificar descripción, tipo, estado o fecha de vencimiento de Pendiente
  - Eliminar Pendiente
  - Buscar Pendiente por descripción
  - Filtrar pendientes por tipo o por estado 
  - Listar todos los pendientes ordenados por id, tipo, estado o fecha de vencimiento tanto ascendente como descendente
  - Exportar pendientes como CSV separado por ; con todos sus campos y con codificación para caracteres especiales en español