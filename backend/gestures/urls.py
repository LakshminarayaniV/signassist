from rest_framework.routers import SimpleRouter
from .views import (
    GestureViewSet,
    GestureSampleViewSet,
    GestureMappingViewSet,
)

app_name = "gestures"

router = SimpleRouter()
router.register("samples", GestureSampleViewSet, basename="gesture-sample")
router.register("mappings", GestureMappingViewSet, basename="gesture-mapping")
router.register("", GestureViewSet, basename="gesture")

urlpatterns = router.urls
