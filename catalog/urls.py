from django.urls import path

from . import views

urlpatterns = [
    path("", views.product_list, name="product_list"),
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
    path("<int:product_id>/eliminar/", views.product_delete, name="product_delete"),
    path("<int:product_id>/stock/", views.product_stock, name="product_stock"),
    path("<int:product_id>/vender/", views.product_sell, name="product_sell"),
    path("cobrar/", views.sale_checkout, name="sale_checkout"),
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
