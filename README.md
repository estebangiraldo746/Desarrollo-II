Descripción del proyecto
FastOrder Pro es un sistema POS académico desarrollado para gestionar las operaciones de ventas e inventario de un restaurante. La aplicación permite registrar productos y recetas, controlar existencias, crear pedidos, confirmar ventas y generar comandas para cocina desde una interfaz web monolítica.

El proyecto fue construido con Python y Django, siguiendo el patrón MVT. Utiliza SQLite como base de datos y renderiza la interfaz mediante Django Templates, HTML5, CSS3, Bootstrap y JavaScript. No implementa una API REST ni un frontend separado.

Entre sus principales capacidades se encuentran:

Autenticación de usuarios y control de acceso por roles.
Gestión de categorías, productos, imágenes e ingredientes.
Administración de inventario y registros de ingreso.
Recetas con unidades compatibles y conversiones.
Cálculo automático de disponibilidad según los ingredientes de cada producto.
Productos con ingredientes inventariables y no inventariables.
Punto de venta con búsqueda, filtros y selección de productos.
Personalización de ingredientes en los pedidos.
Creación, confirmación y cancelación de pedidos.
Descuento automático de stock al confirmar una venta.
Registro de pagos y ventas realizadas.
Generación y previsualización de comandas.
Estado manual para indicar si una comanda fue enviada a impresión.
Pruebas automáticas de los principales flujos del sistema.
FastOrder Pro fue desarrollado como proyecto académico por etapas, aplicando conceptos de arquitectura MVC/MVT, autenticación, permisos, relaciones entre modelos, transacciones, migraciones de base de datos, pruebas automatizadas y desarrollo de interfaces web con Django.
