"""Explorer-owned presentation tokens, adapted from the PersonLens palette."""
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QStyledItemDelegate, QStyle, QStyleOptionViewItem

BACKGROUND = '#12161f'
PANEL = '#1a202c'
TEXT = '#e2e8f0'
MUTED = '#a0aec0'
ASSET_COLORS = ['#63b3ed', '#f6ad55', '#68d391', '#b794f4', '#fc8181', '#f6e05e',
                '#4fd1c5', '#f687b3', '#b5d46a', '#a3bffa', '#edb98a', '#81c9d6']

# Only the floating overview help label; never inherit a metric's display font.
OVERVIEW_TOOLTIP_STYLE = """
QLabel#overviewCardTooltip {
    background: #253244; color: #e2e8f0; border: 1px solid #63b3ed;
    border-radius: 4px; padding: 6px; margin: 0;
    font-family: "Segoe UI"; font-size: 13px; font-weight: 400;
    min-width: 0; min-height: 0;
}
"""

STYLE = """
QMainWindow, QDialog, QWidget { background: #12161f; color: #e2e8f0; }
QLabel { background: transparent; }
QLabel#portfolio_summary { color: #a0aec0; }
QLabel#startup_heading { font-size: 26px; font-weight: 700; }
QLabel#displayed_definition_notice { color: #fbd38d; background: #382f22; padding: 6px; border-left: 3px solid #d69e2e; }
QPushButton, QToolButton { background: #223144; border: 1px solid #46576d; border-radius: 5px; padding: 6px 10px; color: #e2e8f0; }
QPushButton:hover, QToolButton:hover { background: #2d4055; border-color: #63b3ed; }
QPushButton:pressed, QToolButton:pressed { background: #29445d; }
QPushButton[themeRole="primary"] { background: #2b6cb0; border-color: #63b3ed; color: white; font-weight: 600; }
QPushButton:disabled, QToolButton:disabled { background: #202936; color: #718096; border-color: #303b4a; }
QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus, QAbstractItemView:focus, QDateTimeEdit:focus, QSpinBox:focus { border: 1px solid #90cdf4; }
QLineEdit, QComboBox, QSpinBox, QDateTimeEdit, QPlainTextEdit, QTextBrowser { background: #1a202c; color: #e2e8f0; border: 1px solid #46576d; border-radius: 4px; padding: 5px; selection-background-color: #2b6cb0; }
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled { color: #718096; border-color: #303b4a; }
QComboBox QAbstractItemView { background: #1a202c; color: #e2e8f0; selection-background-color: #29445d; }
QTableView, QListView { background: #1a202c; alternate-background-color: #171e2a; color: #e2e8f0; border: 1px solid #2d3748; gridline-color: #2d3748; selection-background-color: #29445d; selection-color: #ffffff; }
QTableView::item, QListView::item { padding: 4px; }
QListView::item:hover { background: #28394d; }
QHeaderView::section { background: #253244; color: #e2e8f0; border: 0; border-right: 1px solid #384658; padding: 6px; font-weight: 600; }
QTableCornerButton::section { background: #253244; border: 0; }
QTabWidget::pane { border: 1px solid #2d3748; background: #171e2a; }
QTabBar::tab { background: #171e2a; color: #a0aec0; padding: 6px 12px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { background: #223144; color: #e2e8f0; border-bottom-color: #63b3ed; }
QTabBar::tab:hover { color: #90cdf4; }
QTabBar::tab:focus { border: 1px solid #90cdf4; }
QTabWidget#mainTabs > QTabBar::tab { padding: 9px 14px; font-weight: 600; }
QGroupBox { background: #1a202c; border: 1px solid #2d3748; border-radius: 6px; margin-top: 12px; padding: 10px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; color: #90cdf4; }
QMenu { background: #1a202c; color: #e2e8f0; border: 1px solid #46576d; }
QMenu::item { padding: 6px 22px; }
QMenu::item:selected { background: #29445d; }
QMenu::item:disabled { color: #718096; }
QToolTip { background: #253244; color: #e2e8f0; border: 1px solid #63b3ed; padding: 6px; }
QProgressBar { background: #1a202c; color: #e2e8f0; border: 1px solid #46576d; border-radius: 4px; text-align: center; }
QProgressBar::chunk { background: #3182ce; }
QSplitter::handle { background: #35465b; }
QScrollBar:vertical { background: #12161f; width: 11px; }
QScrollBar:horizontal { background: #12161f; height: 11px; }
QScrollBar::handle { background: #4a5568; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: #171e2a; color: #a0aec0; }
"""


class EvidenceDelegate(QStyledItemDelegate):
    """Outline selected evidence without replacing its analytical fill or hatch."""
    def paint(self, painter, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        option = QStyleOptionViewItem(option)
        option.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter, option, index)
        if selected:
            painter.save()
            painter.setPen(QColor('#90cdf4'))
            painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
            painter.restore()


def apply_theme(window):
    # A local palette also covers native Qt indicators and disabled text, without
    # changing another application's palette in an embedded session.
    palette = window.palette()
    for role, color in [(QPalette.ColorRole.Window, BACKGROUND), (QPalette.ColorRole.Base, PANEL),
                        (QPalette.ColorRole.WindowText, TEXT), (QPalette.ColorRole.Text, TEXT),
                        (QPalette.ColorRole.Button, '#223144'), (QPalette.ColorRole.ButtonText, TEXT),
                        (QPalette.ColorRole.Highlight, '#2b6cb0'), (QPalette.ColorRole.HighlightedText, '#ffffff')]:
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor('#718096'))
    window.setPalette(palette)
    window.setStyleSheet(STYLE)


def style_plot(plot):
    plot.setBackground(BACKGROUND)
    plot.getPlotItem().titleLabel.opts['color'] = TEXT
    title = plot.getPlotItem().titleLabel
    title.setText(title.text, color=TEXT)
    for name in ('bottom', 'left', 'top', 'right'):
        axis = plot.getAxis(name)
        axis.setPen('#718096')
        axis.setTextPen(MUTED)
        axis.setLabel(**{'color': TEXT})
    plot.showGrid(x=True, y=True, alpha=.18)
