import gc
import threading
from pathlib import Path
import json

from app.core.config import get_settings
from app.services.memory import log_memory


class XRayModel:
    def __init__(self):
        settings = get_settings()

        self.model_path = self._resolve_path(settings.xray_model_path, settings.project_root)
        self.classes_path = self._resolve_path(settings.xray_classes_path, settings.project_root)

        # Keep the API lightweight at startup. PyTorch is loaded only when an
        # image-analysis request actually needs the X-ray model.
        self.device = None
        self.model = None
        self.classes = []
        self.transform = None
        self._torch = None
        self.image_size = None
        self.model_version = "local-checkpoint"
        self._load_lock = threading.Lock()

    @staticmethod
    def _resolve_path(path: str, project_root: Path) -> Path:
        candidate = Path(path)
        return candidate if candidate.is_absolute() else (project_root / candidate).resolve()

    def _load(self):
        if self.model is not None:
            return
        with self._load_lock:
            if self.model is not None:
                return
            log_memory("before_import_torch")
            import torch
            from torch import nn
            log_memory("after_import_torch")
            from torchvision import models, transforms
            log_memory("after_import_torchvision")

            self._torch = torch
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            if not self.model_path.exists():
                raise FileNotFoundError(f"X-ray model not found: {self.model_path}")
            if not self.classes_path.exists():
                raise FileNotFoundError(f"X-ray classes file not found: {self.classes_path}")

            self.classes = json.loads(self.classes_path.read_text(encoding="utf-8"))
            if not isinstance(self.classes, list) or not self.classes or not all(isinstance(name, str) for name in self.classes):
                raise ValueError("X-ray classes file must contain a non-empty list of class names.")

            log_memory("before_checkpoint_loading")
            try:
                checkpoint = torch.load(
                    self.model_path,
                    map_location="cpu",
                    weights_only=True,
                    mmap=True,
                )
            except TypeError:
                # Older supported PyTorch versions do not expose mmap.
                checkpoint = torch.load(self.model_path, map_location="cpu", weights_only=True)
            log_memory("after_checkpoint_loading")
            checkpoint_classes = checkpoint.get("classes") if isinstance(checkpoint, dict) else None
            if checkpoint_classes is not None and checkpoint_classes != self.classes:
                raise ValueError("The X-ray checkpoint labels do not match classes.json.")
            image_size = checkpoint.get("image_size", 224) if isinstance(checkpoint, dict) else 224
            if not isinstance(image_size, int) or not 32 <= image_size <= 1024:
                raise ValueError("The X-ray checkpoint contains an invalid input image size.")
            self.image_size = image_size
            self.transform = transforms.Compose([
                transforms.Resize((self.image_size, self.image_size)),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ])

            log_memory("before_model_construction")
            model = models.densenet121(weights=None)
            model.classifier = nn.Linear(model.classifier.in_features, len(self.classes))
            log_memory("after_model_construction")
            state_dict = checkpoint.get("model_state") if isinstance(checkpoint, dict) and "model_state" in checkpoint else checkpoint
            try:
                # When supported, assign checkpoint tensors directly instead
                # of allocating a second full parameter copy.
                model.load_state_dict(state_dict, assign=True)
            except TypeError:
                model.load_state_dict(state_dict)
            model.to(self.device)
            model.eval()
            self.model = model
            # The checkpoint and state dict are no longer needed after loading.
            del checkpoint, state_dict
            gc.collect()
            log_memory("after_model_load")

    def predict(self, local_path: str) -> dict:
        self._load()

        from PIL import Image, ImageOps
        torch = self._torch

        log_memory("before_image_open")
        try:
            with Image.open(local_path) as source_image:
                image = ImageOps.exif_transpose(source_image).convert("RGB")
        except Exception as exc:
            raise ValueError("The stored X-ray is not a valid PNG or JPEG image.") from exc
        try:
            tensor = self.transform(image).unsqueeze(0).to(self.device)
        finally:
            image.close()
        log_memory("after_image_resize")

        logits = probabilities = confidence = index = None
        try:
            log_memory("before_inference")
            with torch.inference_mode():
                logits = self.model(tensor)
                probabilities = torch.softmax(logits, dim=1)
                confidence, index = torch.max(probabilities, dim=1)
                predicted_class = self.classes[index.item()]
                confidence_value = float(confidence.item())
                probabilities_dict = {
                    self.classes[i]: float(probabilities[0][i].item())
                    for i in range(len(self.classes))
                }
        finally:
            del tensor
            if logits is not None:
                del logits
            if probabilities is not None:
                del probabilities
            if confidence is not None:
                del confidence
            if index is not None:
                del index
            gc.collect()
            log_memory("after_inference")

        return {
            "prediction": predicted_class,
            "confidence": round(confidence_value, 4),
            "probabilities": probabilities_dict,
            "model_status": "available",
            "model_architecture": "DenseNet-121",
            "model_version": self.model_version,
            "input_size": self.image_size,
            "training_data_provenance": "Not established from the checkpoint metadata available in this repository.",
            "clinical_note": "Binary NORMAL/PNEUMONIA research classifier only; not a radiology report, diagnosis, or screen for other chest diseases. Scores are not clinically calibrated.",
        }


xray_model = XRayModel()
