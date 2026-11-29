import json
from dataclasses import dataclass, field
from typing import Any, Dict, List
import yaml


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str] = field(default_factory=list)
    steps: List[Dict[str, Any]] = field(default_factory=list)


class ConfigValidator:
    def validate(self, config: str, config_format: str = "yaml") -> ValidationResult:
        fmt = (config_format or "yaml").strip().lower()
        if fmt not in ("yaml", "yml", "json"):
            return ValidationResult(
                valid=False,
                errors=[
                    f"Неподдерживаемый формат конфигурации: {config_format}. "
                    "Ожидается yaml или json."
                ],
            )

        try:
            if fmt == "json":
                parsed = json.loads(config)
            else:
                parsed = yaml.safe_load(config)
        except Exception as exc:
            return ValidationResult(
                valid=False, errors=[f"Ошибка парсинга {fmt.upper()}: {exc}"]
            )

        if not isinstance(parsed, dict):
            return ValidationResult(
                valid=False, errors=["Конфигурация должна быть объектом/словарём."]
            )

        raw_steps = parsed.get("steps")
        if not isinstance(raw_steps, list) or len(raw_steps) == 0:
            return ValidationResult(
                valid=False,
                errors=["Конфигурация должна содержать непустой список 'steps'."],
            )

        errors: List[str] = []
        normalized_steps: List[Dict[str, Any]] = []
        seen_positions = set()

        for idx, item in enumerate(raw_steps, start=1):
            if not isinstance(item, dict):
                errors.append(f"Шаг #{idx} должен быть объектом.")
                continue
            name = str(item.get("name", "")).strip()
            image = str(item.get("image", "")).strip()
            command = str(item.get("command", "")).strip()
            position = item.get("position", idx)

            if not name:
                errors.append(f"Шаг #{idx}: отсутствует поле 'name'.")
            if not image:
                errors.append(f"Шаг #{idx}: отсутствует поле 'image'.")
            if not command:
                errors.append(f"Шаг #{idx}: отсутствует поле 'command'.")
            if not isinstance(position, int) or position < 1:
                errors.append(
                    f"Шаг #{idx}: 'position' должен быть положительным целым числом."
                )
            elif position in seen_positions:
                errors.append(f"Шаг #{idx}: дублирующаяся позиция шага {position}.")
            else:
                seen_positions.add(position)

            if name and image and command:
                normalized_steps.append(
                    {
                        "name": name,
                        "image": image,
                        "command": command,
                        "position": position if isinstance(position, int) else idx,
                    }
                )

        if errors:
            return ValidationResult(valid=False, errors=errors)

        normalized_steps.sort(key=lambda s: s["position"])
        return ValidationResult(valid=True, errors=[], steps=normalized_steps)
