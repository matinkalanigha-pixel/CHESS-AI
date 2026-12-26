from pathlib import Path

import cv2
import numpy as np


LABELS = {
    "P": "White Pawn",
    "N": "White Knight",
    "B": "White Bishop",
    "R": "White Rook",
    "Q": "White Queen",
    "K": "White King",
    "p": "Black Pawn",
    "n": "Black Knight",
    "b": "Black Bishop",
    "r": "Black Rook",
    "q": "Black Queen",
    "k": "Black King",
}

EMPTY_LABEL = "."


class PieceClassifier:
    """
    Lightweight local visual classifier.

    Uses a NumPy-based HOG implementation instead of
    cv2.HOGDescriptor, so it does not depend on that
    OpenCV feature.
    """

    def __init__(self, template_dir="data/vision/templates"):
        self.template_dir = Path(template_dir)
        self.template_dir.mkdir(parents=True, exist_ok=True)
        # Classification is called for every square. Cache processed template
        # features so each read does not decode and calculate HOG repeatedly.
        self._templates_cache = None

    @staticmethod
    def normalize(image):
        return cv2.resize(
            image,
            (64, 64),
            interpolation=cv2.INTER_AREA
        )

    @staticmethod
    def calculate_hog(silhouette):
        """
        Calculate a simplified HOG descriptor using NumPy.

        Image: 64x64
        Cell: 8x8
        Orientation bins: 9
        """

        image = silhouette.astype(np.float32) / 255.0

        # Image gradients
        gradient_y, gradient_x = np.gradient(image)

        magnitude = np.sqrt(
            gradient_x ** 2 + gradient_y ** 2
        )

        angle = np.degrees(
            np.arctan2(gradient_y, gradient_x)
        ) % 180.0

        cell_size = 8
        bins = 9
        bin_width = 180.0 / bins

        descriptor = []

        for cell_y in range(8):
            for cell_x in range(8):

                y1 = cell_y * cell_size
                y2 = y1 + cell_size

                x1 = cell_x * cell_size
                x2 = x1 + cell_size

                cell_magnitude = magnitude[y1:y2, x1:x2]
                cell_angle = angle[y1:y2, x1:x2]

                histogram = np.zeros(bins, dtype=np.float32)

                bin_indices = (
                    cell_angle / bin_width
                ).astype(np.int32) % bins

                for bin_index in range(bins):
                    histogram[bin_index] = np.sum(
                        cell_magnitude[bin_indices == bin_index]
                    )

                norm = np.linalg.norm(histogram)

                if norm > 0:
                    histogram /= norm

                descriptor.extend(histogram)

        features = np.asarray(descriptor, dtype=np.float32)

        norm = np.linalg.norm(features)

        if norm > 0:
            features /= norm

        return features

    def extract_features(self, image):
        image = self.normalize(image)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

        # Estimate square background from its border.
        border = np.concatenate([
            image[:6, :, :].reshape(-1, 3),
            image[-6:, :, :].reshape(-1, 3),
            image[:, :6, :].reshape(-1, 3),
            image[:, -6:, :].reshape(-1, 3),
        ])

        background = np.median(border, axis=0)

        difference = np.linalg.norm(
            image.astype(np.float32) - background,
            axis=2
        )

        mask = (difference > 22).astype(np.uint8) * 255

        kernel = np.ones((3, 3), np.uint8)

        mask = cv2.morphologyEx(
            mask,
            cv2.MORPH_OPEN,
            kernel
        )

        mask = cv2.morphologyEx(
            mask,
            cv2.MORPH_CLOSE,
            kernel
        )

        # Remove tiny isolated image noise.
        count, components, stats, _ = (
            cv2.connectedComponentsWithStats(mask, 8)
        )

        clean = np.zeros_like(mask)

        for component in range(1, count):
            area = stats[component, cv2.CC_STAT_AREA]

            if area >= 5:
                clean[components == component] = 255

        occupancy = float(
            np.count_nonzero(clean)
        ) / clean.size

        if occupancy < 0.012:
            return None

        ys, xs = np.where(clean > 0)

        if len(xs) == 0:
            return None

        x1, x2 = xs.min(), xs.max() + 1
        y1, y2 = ys.min(), ys.max() + 1

        cropped = clean[y1:y2, x1:x2]

        # Center the silhouette.
        h, w = cropped.shape
        scale = 48.0 / max(h, w)

        new_w = max(1, int(w * scale))
        new_h = max(1, int(h * scale))

        resized = cv2.resize(
            cropped,
            (new_w, new_h),
            interpolation=cv2.INTER_AREA
        )

        silhouette = np.zeros(
            (64, 64),
            dtype=np.uint8
        )

        px = (64 - new_w) // 2
        py = (64 - new_h) // 2

        silhouette[
            py:py + new_h,
            px:px + new_w
        ] = resized

        hog_features = self.calculate_hog(silhouette)

        foreground = gray[clean > 0]

        brightness = (
            float(np.mean(foreground)) / 255.0
            if len(foreground)
            else 0.5
        )

        return {
            "hog": hog_features,
            "brightness": brightness,
            "occupancy": occupancy,
            "silhouette": silhouette,
        }

    @staticmethod
    def distance(first, second):
        cosine = float(
            np.dot(first["hog"], second["hog"])
        )

        shape_distance = 1.0 - max(
            -1.0,
            min(1.0, cosine)
        )

        color_distance = abs(
            first["brightness"] - second["brightness"]
        )

        return (
            shape_distance * 0.85
            + color_distance * 0.15
        )

    def add_template(self, image, label):
        if label not in LABELS:
            raise ValueError(f"Invalid piece label: {label}")

        folder = self.template_dir / label
        folder.mkdir(parents=True, exist_ok=True)

        existing = list(folder.glob("*.png"))

        filename = folder / (
            f"sample_{len(existing) + 1:04d}.png"
        )

        if not cv2.imwrite(
            str(filename),
            self.normalize(image)
        ):
            raise OSError(
                f"Could not save template: {filename}"
            )

        self._templates_cache = None
        return filename

    def load_templates(self, force=False):
        if self._templates_cache is not None and not force:
            return list(self._templates_cache)

        templates = []

        for label, description in LABELS.items():
            folder = self.template_dir / label

            if not folder.exists():
                continue

            for path in sorted(folder.glob("*.png")):
                image = cv2.imread(str(path))

                if image is None:
                    continue

                features = self.extract_features(image)

                if features is not None:
                    templates.append({
                        "label": label,
                        "description": description,
                        "features": features,
                        "path": str(path),
                    })

        self._templates_cache = tuple(templates)
        return list(self._templates_cache)

    def refresh_templates(self):
        """Force templates added externally to be reloaded."""
        return self.load_templates(force=True)

    def classify(self, image, max_distance=0.28, *, threshold=None):
        # ``threshold`` is kept as a compatibility alias used by older
        # PositionReader versions; new callers should use max_distance.
        if threshold is not None:
            max_distance = float(threshold)
        if not 0.0 <= max_distance <= 2.0:
            raise ValueError("max_distance must be between 0 and 2")

        features = self.extract_features(image)

        if features is None:
            return ".", 1.0

        templates = self.load_templates()

        if not templates:
            return "?", 0.0

        ranked = []

        for template in templates:
            score = self.distance(
                features,
                template["features"]
            )

            ranked.append((
                score,
                template["label"]
            ))

        ranked.sort(key=lambda item: item[0])

        best_score, best_label = ranked[0]

        if best_score > max_distance:
            return "?", best_score

        return best_label, best_score

    def group_similar(self, squares, threshold=0.22):
        """
        Group visually similar squares.

        Groups are suggestions and must be confirmed.
        """

        items = []

        for index, square in enumerate(squares):
            features = self.extract_features(square)

            if features is not None:
                items.append({
                    "index": index,
                    "image": square,
                    "features": features,
                })

        groups = []

        for item in items:
            best_group = None
            best_distance = float("inf")

            for group in groups:
                distances = [
                    self.distance(
                        item["features"],
                        member["features"]
                    )
                    for member in group
                ]

                average = sum(distances) / len(distances)

                if (
                    average < threshold
                    and average < best_distance
                ):
                    best_distance = average
                    best_group = group

            if best_group is None:
                groups.append([item])
            else:
                best_group.append(item)

        return groups

    def show_group(self, group, title):
        tile_size = 112
        columns = 4

        rows = (
            len(group) + columns - 1
        ) // columns

        canvas = np.zeros(
            (rows * tile_size, columns * tile_size, 3),
            dtype=np.uint8
        )

        for index, item in enumerate(group):
            row = index // columns
            col = index % columns

            tile = cv2.resize(
                item["image"],
                (96, 96),
                interpolation=cv2.INTER_AREA
            )

            y = row * tile_size + 4
            x = col * tile_size + 8

            canvas[y:y + 96, x:x + 96] = tile

            cv2.putText(
                canvas,
                f"#{item['index'] + 1}",
                (x, y + 108),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                (255, 255, 255),
                1,
            )

        cv2.imshow(title, canvas)
        cv2.waitKey(1)

    def learn_from_image(self, squares):
        groups = self.group_similar(squares)

        print("\nCHESS-AI AUTO-LEARNING")
        print("=====================")
        print(f"Candidate groups: {len(groups)}")
        print("Labels: P N B R Q K (white)")
        print("        p n b r q k (black)")
        print("        s = skip group")
        print("        q = finish learning\n")

        learned = 0

        for number, group in enumerate(groups, 1):
            title = f"Candidate group {number}"

            self.show_group(group, title)

            print(
                f"\nGroup {number}: "
                f"{len(group)} similar squares"
            )

            print(
                "Square indexes:",
                [item["index"] + 1 for item in group]
            )

            answer = input(
                "Identify this group "
                "(P/N/B/R/Q/K, lowercase for black, "
                "s to skip, q to quit): "
            ).strip()

            cv2.destroyWindow(title)

            if answer.lower() == "q":
                break

            if answer.lower() == "s":
                continue

            if answer not in LABELS:
                print("Invalid label. Group skipped.")
                continue

            for item in group:
                path = self.add_template(
                    item["image"],
                    answer
                )

                learned += 1
                print(f"Saved: {path}")

        cv2.destroyAllWindows()

        print(
            f"\nLearning finished. New samples: {learned}"
        )

        return learned
