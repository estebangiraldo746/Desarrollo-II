from django.urls import path

from . import views

urlpatterns = [
    path("", views.product_list, name="product_list"),
    path("caja/", views.cashbox, name="cashbox"),
    path("caja/abrir/", views.cashbox_open, name="cashbox_open"),
    path("caja/retomar/", views.cashbox_resume, name="cashbox_resume"),
    path("caja/cerrar/", views.cashbox_close, name="cashbox_close"),
    path("reportes/ventas/", views.sales_report, name="sales_report"),
    path("categorias/", views.category_list, name="category_list"),
    path("categorias/crear/", views.category_create, name="category_create"),
    path(
        "categorias/<int:category_id>/eliminar/",
        views.category_delete,
        name="category_delete",
    ),
    path("inventario/", views.inventory, name="inventory"),
    path("crear/", views.product_form, name="product_create"),
    path("<int:product_id>/editar/", views.product_form, name="product_edit"),
    path("<int:product_id>/retirar/", views.product_deactivate, name="product_deactivate"),
    path("<int:product_id>/restaurar/", views.product_reactivate, name="product_reactivate"),
    path("<int:product_id>/eliminar/", views.product_delete, name="product_delete"),
    path("<int:product_id>/stock/", views.product_stock, name="product_stock"),
    path("<int:product_id>/vender/", views.product_sell, name="product_sell"),
    path("cobrar/", views.sale_checkout, name="sale_checkout"),
    path("pedidos/", views.order_list, name="order_list"),
    path("pedidos/<int:order_id>/", views.order_detail, name="order_detail"),
    path(
        "pedidos/<int:order_id>/lineas/agregar/",
        views.order_line_add,
        name="order_line_add",
    ),
    path(
        "pedidos/<int:order_id>/lineas/<int:line_id>/eliminar/",
        views.order_line_remove,
        name="order_line_remove",
    ),
    path(
        "pedidos/<int:order_id>/cancelar/",
        views.order_cancel,
        name="order_cancel",
    ),
    path(
        "pedidos/<int:order_id>/confirmar/",
        views.order_confirm,
        name="order_confirm",
    ),
    path(
        "pedidos/<int:order_id>/pago/",
        views.order_mark_paid,
        name="order_mark_paid",
    ),
    path(
        "pedidos/<int:order_id>/lineas/<int:line_id>/devolver/",
        views.order_return,
        name="order_return",
    ),
    path(
        "pedidos/<int:order_id>/descuento/",
        views.order_discount_approve,
        name="order_discount_approve",
    ),
    path(
        "pedidos/<int:order_id>/descuento/correo/",
        views.order_discount_email_request,
        name="order_discount_email_request",
    ),
    path(
        "pedidos/descuento/confirmar/<str:token>/",
        views.order_discount_email_confirm,
        name="order_discount_email_confirm",
    ),
    path(
        "pedidos/<int:order_id>/impresion/",
        views.order_toggle_print_status,
        name="order_toggle_print_status",
    ),
    path(
        "pedidos/<int:order_id>/comanda/",
        views.order_ticket,
        name="order_ticket",
    ),
    path(
        "pedidos/<int:order_id>/tiquete/",
        views.order_receipt,
        name="order_receipt",
    ),
    path("<int:product_id>/receta/", views.product_recipe, name="product_recipe"),
    path(
        "<int:product_id>/receta/<int:recipe_id>/eliminar/",
        views.recipe_remove,
        name="recipe_remove",
    ),
    path("ingredientes/", views.ingredient_list, name="ingredient_list"),
    path("ingredientes/crear/", views.ingredient_form, name="ingredient_create"),
    path(
        "ingredientes/<int:ingredient_id>/editar/",
        views.ingredient_form,
        name="ingredient_edit",
    ),
    path(
        "ingredientes/<int:ingredient_id>/eliminar/",
        views.ingredient_delete,
        name="ingredient_delete",
    ),
]
