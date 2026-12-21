from django.urls import path
from rest_framework.routers import SimpleRouter
from .views import ModelArtifactViewSet, ModelArtifactUploadView

app_name = "model_artifacts"

router = SimpleRouter()
router.register("", ModelArtifactViewSet, basename="model-artifact")

urlpatterns = [
    path("upload/", ModelArtifactUploadView.as_view(), name="model-artifact-upload"),
] + router.urls
