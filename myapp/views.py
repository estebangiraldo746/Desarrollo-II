from django.shortcuts import render
from django.http import HttpResponse, JsonResponse
from .models import Project
# Create your views here.

def hello(request, username):
    return HttpResponse("<h2> Hola profe, %s</h2>" % username)


def index(request):
    return HttpResponse("Index page")

def project(request):
    projects = list(Project.objects.values())
    return JsonResponse(projects, safe=False)

def tasks(request):
    return HttpResponse("Tasks page")