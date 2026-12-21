"""A filtered view of archived experiments using the normal Studio transport and viewport."""

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QLineEdit

from rua.studio.desktop import Window


class PhysicalReview(Window):
    def __init__(self, worker):
        self.all_runs = {}
        super().__init__(worker, legacy=None, idle_preview=False)
        self.setWindowTitle("RUA Studio   /   E002B  +  E005   /   只读回放")
        self.nav[0].hide()
        self.nav[2].hide()
        self.nav[1].setText("物理实验回放  ·  只读")
        self.category.blockSignals(True)
        self.category.clear()
        for kind, text in [
            ("E005", "E005  ·  确认组"),
            ("E005-pilot", "E005  ·  预检"),
            ("E002B", "E002B  ·  复现与开发"),
        ]:
            self.category.addItem(text, kind)
        self.category.blockSignals(False)
        self.search = QLineEdit()
        self.search.setPlaceholderText("方法 / 情景 / 种子，例如 110 miss_push")
        self.panels[1].box.insertWidget(2, self.search)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.list_runs)
        self.search.textChanged.connect(lambda: self.delay.start(250))
        self.category.currentIndexChanged.connect(self.search.clear)
        self.select(1)
        self.back.hide()
        self.nav[1].setEnabled(False)

    def receive(self, topic, data):
        if topic == "catalogue":
            if not self.all_runs:
                self.pending = next(
                    (
                        key
                        for key, v in data.items()
                        if v[1:5] == ["E005", "adaptive", "miss_push", 110]
                    ),
                    "",
                )
            self.all_runs = data
        super().receive(topic, data)

    def list_runs(self, *args, **kwargs):
        terms = self.search.text().lower().split()
        self.catalogue = {
            k: v
            for k, v in self.all_runs.items()
            if all(term in " ".join(map(str, v[2:5])).lower() for term in terms)
        }
        super().list_runs(*args, **kwargs)
