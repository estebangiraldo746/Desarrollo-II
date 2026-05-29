from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('hello/<str:username>', views.hello, name='hello'),
    path('project', views.project, name='project'),
    path('tasks', views.tasks, name='tasks')
]
