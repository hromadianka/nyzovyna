from ckeditor_uploader.backends import DummyBackend
from ckeditor_uploader.views import ImageUploadView
from django.http import JsonResponse

from .uploads import validate_image

_upload = ImageUploadView.as_view()


class ValidatedImageBackend(DummyBackend):
    """Stores the file as it came. Cloudinary uploads what is left to read in the file, and the Pillow backend leaves
    it read past the header and its thumbnail buffer read to the end, so both arrived broken. The extension check of
    the dummy backend would refuse WebP, which validate_image has already accepted by its content."""
    is_image = True


def ckeditor_upload(request):
    """CKEditor upload endpoint with CSRF protection kept on and the same image checks as the model fields."""
    uploaded = request.FILES.get('upload') if request.method == 'POST' else None
    if uploaded is not None:
        error = validate_image(uploaded)
        if error:
            return JsonResponse({'uploaded': 0, 'error': {'message': error}}, status=400)
    return _upload(request)
