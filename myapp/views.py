from django.shortcuts import render, redirect
from django.http import HttpResponse, JsonResponse
from django.contrib.auth.decorators import login_required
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

def welcome(request):
    """Welcome page that shows different content based on auth status"""
    if request.user.is_authenticated:
        return redirect('user_list')
    else:
        return render(request, 'welcome.html')