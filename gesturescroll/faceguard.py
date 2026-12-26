"""Drops 'hands' that MediaPipe finds on the user's face.

The face is located with OpenCV's bundled Haar face detector (offline, part of the
opencv package already installed). It runs every few frames on a small grey copy;
the boxes are remembered briefly in between. A hand with most of its landmarks
inside a face box is discarded before the program picks which hand to follow.
"""

INSIDE_FRAC = 0.7


def on_face(lm, boxes, width, height):
    """True if at least INSIDE_FRAC of the landmarks fall inside one face box (pixels)."""
    for (x, y, w, h) in boxes:
        inside = sum(1 for p in lm if x <= p[0] * width <= x + w and y <= p[1] * height <= y + h)
        if inside >= INSIDE_FRAC * len(lm):
            return True
    return False


def haar_detector():
    import cv2
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if cascade.empty():
        return None

    def detect(frame):
        small = cv2.resize(frame, (frame.shape[1] // 2, frame.shape[0] // 2))
        grey = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        found = cascade.detectMultiScale(grey, 1.15, 5, minSize=(40, 40))
        # back to full-frame pixels, enlarged a little: the detector's box is tight on the face
        boxes = []
        for (x, y, w, h) in found:
            X, Y, W, H = 2 * x, 2 * y, 2 * w, 2 * h
            boxes.append((X - 0.1 * W, Y - 0.2 * H, 1.2 * W, 1.4 * H))
        return boxes
    return detect


class FaceGuard:
    def __init__(self, detect=None, every=4, keep_s=0.8):
        self.detect = detect
        self.every, self.keep_s = every, keep_s
        self.n = 0
        self.boxes, self.boxes_t = [], float("-inf")

    def filter(self, hands, frame, t):
        if self.detect is None or not hands:
            return hands
        if self.n % self.every == 0:
            found = list(self.detect(frame))
            if found:
                self.boxes, self.boxes_t = found, t
        self.n += 1
        if t - self.boxes_t > self.keep_s:
            self.boxes = []
        if not self.boxes:
            return hands
        h, w = frame.shape[:2]
        return [hand for hand in hands if not on_face(hand[2], self.boxes, w, h)]
