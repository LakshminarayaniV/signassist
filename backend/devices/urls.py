from rest_framework.routers import SimpleRouter
from .views import DeviceViewSet

app_name = "devices"

router = SimpleRouter()
router.register("", DeviceViewSet, basename="device")

urlpatterns = router.urls
