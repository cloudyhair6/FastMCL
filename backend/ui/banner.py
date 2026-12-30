"""3D Skin Banner widget, skin uploader/animation dialog, and personalisation options dialog."""
from __future__ import annotations

import os
from typing import Optional

from backend.ui._qt import Qt, QtCore, QtGui, QtWidgets, import_qt_webengine
QUrl, QUrlQuery = QtCore.QUrl, QtCore.QUrlQuery
QColor, QFont, QPixmap = QtGui.QColor, QtGui.QFont, QtGui.QPixmap
QApplication = QtWidgets.QApplication
QCheckBox = QtWidgets.QCheckBox
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QFileDialog = QtWidgets.QFileDialog
QGroupBox = QtWidgets.QGroupBox
QHBoxLayout = QtWidgets.QHBoxLayout
QLabel = QtWidgets.QLabel
QMessageBox = QtWidgets.QMessageBox
QProgressDialog = QtWidgets.QProgressDialog
QPushButton = QtWidgets.QPushButton
QRadioButton = QtWidgets.QRadioButton
QSizePolicy = QtWidgets.QSizePolicy
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget

from backend.ui._compat import (
    bridge_call,
    calculate_locator_bar_color,
    fetch_player_textures,
    get_active_profile_id,
    get_image_path,
    load_launcher_config,
    save_launcher_config,
)
from backend.ui.theme import (
    _get_cache_root,
    _get_themed_svg_path,
    _render_svg_pixmap,
    _safe_widget_delay,
    get_effective_is_dark,
    get_theme_window_bg_hex,
    load_personalisation_options as _theme_load_personalisation_options,
    save_personalisation_options as _theme_save_personalisation_options,
)
from backend.ui.widgets import LocatorBarWidget, _configure_skin_webview


def get_animation_js(anim_type):
    inner = ""
    if anim_type == "idle":
        inner = """
            window.skinViewer.animation = new skinview3d.IdleAnimation();
            window.skinViewer.playerObject.backEquipment = window.hasCapeLoaded ? 'cape' : null;
            if (!window.hasCapeLoaded && window.skinViewer.playerObject.cape) window.skinViewer.playerObject.cape.visible = false;
            window.skinViewer.playerObject.rotation.x = 0;
            window.skinViewer.playerObject.rotation.y = 0;
            window.skinViewer.playerObject.position.y = 0;
        """
    elif anim_type == "walk":
        inner = """
            window.skinViewer.animation = new skinview3d.WalkingAnimation();
            window.skinViewer.playerObject.backEquipment = window.hasCapeLoaded ? 'cape' : null;
            if (!window.hasCapeLoaded && window.skinViewer.playerObject.cape) window.skinViewer.playerObject.cape.visible = false;
            window.skinViewer.playerObject.rotation.x = 0;
            window.skinViewer.playerObject.rotation.y = 0;
            window.skinViewer.playerObject.position.y = 0;
        """
    elif anim_type == "swim":
        inner = """
            window.skinViewer.playerObject.backEquipment = window.hasCapeLoaded ? 'cape' : null;
            if (!window.hasCapeLoaded && window.skinViewer.playerObject.cape) window.skinViewer.playerObject.cape.visible = false;
            window.skinViewer.animation = new skinview3d.FunctionAnimation(function(player, progress, delta) {
                try {
                    player.rotation.x = Math.PI / 2;
                    player.rotation.y = 0;
                    player.rotation.z = 0;
                    let phase = (progress * 3) % (Math.PI * 2);
                    let zOffset, xOffset;
                    if (phase < Math.PI) {
                        let p = phase / Math.PI;
                        zOffset = Math.sin(p * Math.PI / 2) * 1.5;
                        xOffset = Math.sin(p * Math.PI / 2) * 0.4;
                    } else {
                        let p = (phase - Math.PI) / Math.PI;
                        zOffset = Math.cos(p * Math.PI / 2) * 1.5;
                        xOffset = Math.sin(p * Math.PI) * 1.2 + Math.cos(p * Math.PI / 2) * 0.4;
                    }
                    player.skin.leftArm.rotation.z = zOffset;
                    player.skin.rightArm.rotation.z = -zOffset;
                    player.skin.leftArm.rotation.x = Math.PI + xOffset;
                    player.skin.rightArm.rotation.x = Math.PI + xOffset;
                    player.skin.leftLeg.rotation.x = 0.6 * Math.sin(progress * 6);
                    player.skin.rightLeg.rotation.x = 0.6 * Math.sin(progress * 6 + Math.PI);
                    player.skin.leftLeg.rotation.z = 0;
                    player.skin.rightLeg.rotation.z = 0;
                    player.skin.head.rotation.x = -Math.PI / 4;
                    player.skin.head.rotation.y = 0;
                } catch(e) { console.error("Swim err: ", e); }
            });
        """
    elif anim_type == "fly":
        inner = """
            window.skinViewer.playerObject.backEquipment = 'elytra';
            window.skinViewer.animation = new skinview3d.FunctionAnimation(function(player, progress, delta) {
                try {
                    player.rotation.x = Math.PI / 2;
                    player.rotation.y = 0;
                    player.rotation.z = 0;
                    player.elytra.leftWing.rotation.x = 0.3;
                    player.elytra.leftWing.rotation.z = 1.2;
                    player.elytra.rightWing.rotation.x = 0.3;
                    player.elytra.rightWing.rotation.z = -1.2;
                    let t = progress * 8;
                    player.skin.leftArm.rotation.x = 0.2 * Math.sin(t + Math.PI);
                    player.skin.rightArm.rotation.x = 0.2 * Math.sin(t);
                    player.skin.leftArm.rotation.z = 0;
                    player.skin.rightArm.rotation.z = 0;
                    player.skin.leftLeg.rotation.x = 0.2 * Math.sin(t);
                    player.skin.rightLeg.rotation.x = 0.2 * Math.sin(t + Math.PI);
                    player.skin.leftLeg.rotation.z = 0;
                    player.skin.rightLeg.rotation.z = 0;
                    player.skin.head.rotation.x = -Math.PI / 4;
                    player.skin.head.rotation.y = 0;
                } catch(e) { console.error("Fly err: ", e); }
            });
        """
    else:
        return ""

    template = """
        (function() {
            function applyAnim() {
                if (window.skinViewer && window.skinViewer.playerObject) {
                    {inner_code}
                } else {
                    setTimeout(applyAnim, 50);
                }
            }
            applyAnim();
        })();
    """
    return template.replace("{inner_code}", inner)



class ChangeSkinDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change Skin / Cape")
        self.setFixedSize(650, 520)
        
        # Local paths for preview
        self.preview_skin_path = None
        self.original_skin_path = None
        self.is_slim = False
        
        self.auth_data = parent.auth_data if hasattr(parent, 'auth_data') else {}
        self.owned_capes = []
        self.active_cape_id = None
        
        # Fetch capes
        access_token = self.auth_data.get('mc_access_token')
        if access_token:
            import requests
            try:
                resp = requests.get("https://api.minecraftservices.com/minecraft/profile", 
                                    headers={"Authorization": f"Bearer {access_token}"})
                if resp.status_code == 200:
                    profile = resp.json()
                    self.owned_capes = profile.get('capes', [])
                    for cape in self.owned_capes:
                        if cape.get('state') == 'ACTIVE':
                            self.active_cape_id = cape.get('id')
            except Exception as e:
                print(f"Failed to fetch capes: {e}")
        
        import shutil
        cache_dir = str(_get_cache_root() / get_active_profile_id())
        os.makedirs(cache_dir, exist_ok=True)
        if os.path.exists(os.path.join(cache_dir, "skin.png")):
            shutil.copy(os.path.join(cache_dir, "skin.png"), os.path.join(cache_dir, "preview_skin.png"))
            self.preview_skin_path = "preview_skin.png"
            
        self.preview_cape_path = None
        if os.path.exists(os.path.join(cache_dir, "cape.png")):
            shutil.copy(os.path.join(cache_dir, "cape.png"), os.path.join(cache_dir, "preview_cape.png"))
            self.preview_cape_path = "preview_cape.png"
            
        # Background: 3D preview overlaying the whole window
        _, _web_widgets = import_qt_webengine()
        QWebEngineView = _web_widgets.QWebEngineView
        self.web_view = QWebEngineView(self)
        self.web_view.setGeometry(0, 0, 350, 520)
        _configure_skin_webview(self.web_view)
        
        # Right side: Options container overlay
        self.options_container = QWidget(self)
        self.options_container.setGeometry(350, 20, 280, 480)
        
        right_layout = QVBoxLayout(self.options_container)
        right_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        
        # Skin Row
        skin_btn = QPushButton("Browse Skin (.png)")
        skin_btn.clicked.connect(self.browse_skin)
        self.skin_label = QLabel("Current Skin loaded" if self.preview_skin_path else "No file selected")
        right_layout.addWidget(skin_btn)
        right_layout.addWidget(self.skin_label)
        right_layout.addSpacing(15)
        
        # Cape Selection
        self.cape_combo = QComboBox()
        self.cape_combo.addItem("No Cape", None)
        for cape in self.owned_capes:
            self.cape_combo.addItem(cape.get('alias', 'Unknown Cape'), cape.get('id'))
            
        if self.active_cape_id:
            index = self.cape_combo.findData(self.active_cape_id)
            if index >= 0:
                self.cape_combo.setCurrentIndex(index)
                
        self.cape_combo.currentIndexChanged.connect(self.change_cape)
                
        right_layout.addWidget(QLabel("Cape Selection:"))
        right_layout.addWidget(self.cape_combo)
        right_layout.addSpacing(15)
        
        # Model Type
        self.model_combo = QComboBox()
        self.model_combo.addItems(["Classic", "Slim"])
        self.model_combo.currentTextChanged.connect(self.change_model)
        right_layout.addWidget(QLabel("Model Type:"))
        right_layout.addWidget(self.model_combo)
        right_layout.addSpacing(15)
        
        # Animation Controls
        anim_group = QGroupBox("Animation")
        anim_layout = QVBoxLayout()
        
        self.spin_cb = QCheckBox("Toggle Spinning")
        self.spin_cb.setChecked(True)
        self.spin_cb.toggled.connect(self.toggle_spinning)
        anim_layout.addWidget(self.spin_cb)
        
        self.anim_idle = QRadioButton("Idle")
        self.anim_walk = QRadioButton("Walking")
        self.anim_swim = QRadioButton("Swimming")
        self.anim_fly = QRadioButton("Flying (with elytra on)")
        
        self.anim_walk.setChecked(True)
        
        self.anim_idle.toggled.connect(self.change_animation)
        self.anim_walk.toggled.connect(self.change_animation)
        self.anim_swim.toggled.connect(self.change_animation)
        self.anim_fly.toggled.connect(self.change_animation)
        
        anim_layout.addWidget(self.anim_idle)
        anim_layout.addWidget(self.anim_walk)
        anim_layout.addWidget(self.anim_swim)
        anim_layout.addWidget(self.anim_fly)
        
        anim_layout.addSpacing(10)
        self.apply_to_main_cb = QCheckBox("Apply to main page 3d model after saved")
        self.apply_to_main_cb.setChecked(True)
        anim_layout.addWidget(self.apply_to_main_cb)
        
        anim_group.setLayout(anim_layout)
        right_layout.addWidget(anim_group)
        
        right_layout.addStretch()
        
        # Bottom Buttons
        btn_layout = QHBoxLayout()
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self.save_clicked)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(save_btn)
        right_layout.addLayout(btn_layout)
        
        
        self.update_preview()
        
    def browse_skin(self):
        file_name, _ = QFileDialog.getOpenFileName(self, "Select Skin", "", "Images (*.png)")
        if file_name:
            import shutil, time
            cache_dir = str(_get_cache_root() / get_active_profile_id())
            os.makedirs(cache_dir, exist_ok=True)
            self.preview_skin_path = f"preview_skin_{int(time.time())}.png"
            self.original_skin_path = file_name
            shutil.copy(file_name, os.path.join(cache_dir, self.preview_skin_path))
            self.skin_label.setText(os.path.basename(file_name))
            self.update_preview()
            
    def toggle_spinning(self, checked):
        spin_val = 'true' if checked else 'false'
        js = f"""
        (function() {{
            function applySpin() {{
                if (window.skinViewer && window.skinViewer.playerObject) {{
                    window.skinViewer.autoRotate = {spin_val};
                }} else {{
                    setTimeout(applySpin, 50);
                }}
            }}
            applySpin();
        }})();
        """
        self.web_view.page().runJavaScript(js)
        
    def change_animation(self, checked=None):
        print(f"change_animation called, idle={self.anim_idle.isChecked()}, walk={self.anim_walk.isChecked()}, swim={self.anim_swim.isChecked()}, fly={self.anim_fly.isChecked()}")
        
        anim_type = "idle"
        if self.anim_idle.isChecked(): anim_type = "idle"
        elif self.anim_walk.isChecked(): anim_type = "walk"
        elif self.anim_swim.isChecked(): anim_type = "swim"
        elif self.anim_fly.isChecked(): anim_type = "fly"
        
        js = get_animation_js(anim_type)
            
        if js:
            # Test if runJavaScript works at all from here
            self.web_view.page().runJavaScript("console.log('JS TEST FROM change_animation');")
            # Run the actual animation
            wrapped_js = f"try {{ {js} console.log('Animation applied successfully'); }} catch(err) {{ console.error('Animation error: ' + err.message); }}"
            print(f"Running JS (length={len(wrapped_js)})")
            self.web_view.page().runJavaScript(wrapped_js)
            
    def change_cape(self, index):
        cape_id = self.cape_combo.currentData()
        if not cape_id:
            self.preview_cape_path = None
        else:
            cape_url = None
            for cape in self.owned_capes:
                if cape.get('id') == cape_id:
                    cape_url = cape.get('url')
                    break
            
            if cape_url:
                import requests
                import os
                try:
                    r = requests.get(cape_url)
                    if r.status_code == 200:
                        import time
                        cache_dir = str(_get_cache_root() / get_active_profile_id())
                        os.makedirs(cache_dir, exist_ok=True)
                        self.preview_cape_path = f"preview_cape_{int(time.time())}.png"
                        with open(os.path.join(cache_dir, self.preview_cape_path), 'wb') as f:
                            f.write(r.content)
                except:
                    pass
        self.update_preview()
            
    def change_model(self, text):
        self.is_slim = (text == "Slim")
        self.update_preview()
        
    def update_preview(self):
        s_path = self.preview_skin_path if self.preview_skin_path else ""
        c_path = self.preview_cape_path if self.preview_cape_path else ""
        
        import time
        # removed ?v cache busting for local files
        
        model = "slim" if getattr(self, "is_slim", False) else "default"
        back_eq = "elytra" if hasattr(self, "anim_fly") and self.anim_fly.isChecked() else "cape"
        
        if getattr(self, "preview_loaded", False):
            js = f"""
            if (window.skinViewer) {{
                if ("{s_path}") window.skinViewer.loadSkin("{s_path}", {{ model: "{model}" }});
                if ("{c_path}") {{
                    window.hasCapeLoaded = true;
                    window.skinViewer.loadCape("{c_path}", {{ backEquipment: "{back_eq}" }});
                }} else {{
                    window.hasCapeLoaded = false;
                    window.skinViewer.loadCape(null);
                    if (window.skinViewer.playerObject) {{
                        window.skinViewer.playerObject.backEquipment = null;
                        if (window.skinViewer.playerObject.cape) window.skinViewer.playerObject.cape.visible = false;
                    }}
                }}
            }}
            """
            self.web_view.page().runJavaScript(js)
            # Re-apply animation state
            self.change_animation()
            self.toggle_spinning(self.spin_cb.isChecked())
        else:
            from utils import get_active_profile_id
            bg_hex = get_theme_window_bg_hex()
            try:
                self.web_view.page().setBackgroundColor(QColor(bg_hex))
            except Exception:
                pass
            base_url = QUrl.fromLocalFile(str((_get_cache_root() / get_active_profile_id() / "skin_viewer.html").resolve()))
            query = QUrlQuery()
            if s_path: query.addQueryItem("skin", s_path)
            if c_path: query.addQueryItem("cape", c_path)
            query.addQueryItem("model", model)
            query.addQueryItem("back", back_eq)
            query.addQueryItem("offset_x", "150")
            query.addQueryItem("bg", bg_hex)
            base_url.setQuery(query)
            
            self.web_view.load(base_url)
            self.preview_loaded = True
            # Wait for page to actually load before running JS
            self.web_view.loadFinished.connect(self._on_preview_loaded)
            
    def _on_preview_loaded(self, ok):
        if ok:
            try:
                self.web_view.page().runJavaScript("window.__syncViewerSize && window.__syncViewerSize();")
            except RuntimeError:
                pass
            self.change_animation()
            self.toggle_spinning(self.spin_cb.isChecked())

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "web_view", None) and self.web_view.page():
            _safe_widget_delay(
                self,
                40,
                lambda: self.web_view.page().runJavaScript("window.__syncViewerSize && window.__syncViewerSize();")
                if getattr(self, "web_view", None) and self.web_view.page()
                else None,
            )

    def done(self, result):
        if getattr(self, "web_view", None):
            try:
                page = self.web_view.page()
                self.web_view.setPage(None)
                if page:
                    page.deleteLater()
            except Exception:
                pass
        super().done(result)
        
    def save_clicked(self):
        access_token = self.auth_data.get('mc_access_token')
        if not access_token:
            QMessageBox.critical(self, "Error", "Minecraft Access Token not found. Please re-login.")
            if self.parent() and hasattr(self.parent().window(), "login_btn"): self.parent().window().login_btn.setVisible(True)
            return

        progress = QProgressDialog("Updating player profile...", "Cancel", 0, 100, self)
        progress.setWindowTitle("Saving")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setCancelButton(None)
        progress.setValue(10)
        progress.show()
        QApplication.processEvents()

        import requests
        headers = {"Authorization": f"Bearer {access_token}"}

        messages = []
        has_errors = False

        # Handle Skin
        progress.setValue(30)
        QApplication.processEvents()
        if self.original_skin_path:
            progress.setLabelText("Uploading new skin...")
            QApplication.processEvents()
            url = "https://api.minecraftservices.com/minecraft/profile/skins"
            variant = "slim" if self.is_slim else "classic"
            data = {"variant": variant}
            try:
                with open(self.original_skin_path, 'rb') as f:
                    files = {"file": (os.path.basename(self.original_skin_path), f, "image/png")}
                    response = requests.post(url, headers=headers, data=data, files=files)
                if response.status_code == 200:
                    messages.append("Skin successfully updated.")
                else:
                    has_errors = True
                    messages.append(f"Skin Upload Error ({response.status_code}): {response.text}")
                    if response.status_code == 401:
                        if self.parent() and hasattr(self.parent().window(), "login_btn"): self.parent().window().login_btn.setVisible(True)
            except Exception as e:
                has_errors = True
                messages.append(f"Skin Upload Exception: {str(e)}")

        # Handle Cape
        progress.setValue(60)
        QApplication.processEvents()
        selected_cape_id = self.cape_combo.currentData()
        if selected_cape_id != self.active_cape_id:
            progress.setLabelText("Updating cape selection...")
            QApplication.processEvents()
            try:
                if selected_cape_id is None:
                    c_resp = requests.delete("https://api.minecraftservices.com/minecraft/profile/capes/active", headers=headers)
                else:
                    c_resp = requests.put("https://api.minecraftservices.com/minecraft/profile/capes/active", headers=headers, json={"capeId": selected_cape_id})

                if c_resp.status_code in (200, 204):
                    messages.append("Cape successfully updated.")
                else:
                    has_errors = True
                    messages.append(f"Cape Update Error ({c_resp.status_code}): {c_resp.text}")
                    if c_resp.status_code == 401:
                        if self.parent() and hasattr(self.parent().window(), "login_btn"): self.parent().window().login_btn.setVisible(True)
            except Exception as e:
                has_errors = True
                messages.append(f"Cape Update Exception: {str(e)}")

        progress.setValue(90)
        QApplication.processEvents()

        if self.apply_to_main_cb.isChecked():
            config = load_launcher_config()
            if self.anim_idle.isChecked(): config["main_animation"] = "idle"
            elif self.anim_walk.isChecked(): config["main_animation"] = "walk"
            elif self.anim_swim.isChecked(): config["main_animation"] = "swim"
            elif self.anim_fly.isChecked(): config["main_animation"] = "fly"
            config["main_spin"] = self.spin_cb.isChecked()
            save_launcher_config(config)

        progress.setValue(100)
        QApplication.processEvents()

        if not self.original_skin_path and selected_cape_id == self.active_cape_id:
            self.accept()
            return

        if has_errors:
            QMessageBox.critical(self, "Update Failed", "\n".join(messages))
        elif messages:
            QMessageBox.information(self, "Success", "\n".join(messages))
            self.accept()
        else:
            self.accept()



class PersonalisationDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Personalisation")
        self.setMinimumSize(340, 290)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        self.config = load_launcher_config()
        self.options = bridge_call("load_personalisation_options", _theme_load_personalisation_options, self.config)

        theme_row = QHBoxLayout()
        theme_label = QLabel("Theme:")
        theme_label.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Auto (Follow System)", "system")
        self.theme_combo.addItem("Light Mode", "light")
        self.theme_combo.addItem("Dark Mode", "dark")
        current_theme = self.options.get("theme", "system")
        t_idx = self.theme_combo.findData(current_theme)
        if t_idx >= 0:
            self.theme_combo.setCurrentIndex(t_idx)
        theme_row.addWidget(theme_label)
        theme_row.addWidget(self.theme_combo, stretch=1)
        layout.addLayout(theme_row)

        self.checkboxes = {}

        options_map = [
            ("show_3d_skin", "Show 3D Skin Render"),
            ("show_change_skin_btn", "Show Change Skin/Cape Button"),
            ("show_java_profile", "Show Java Profile Info"),
            ("show_xbox_profile", "Show Xbox Profile Info"),
            ("show_xbox_friends", "Show Xbox Friends on Banner"),
            ("show_locator_bar", "Show Locator Bar"),
        ]

        for key, label in options_map:
            cb = QCheckBox(label)
            cb.setChecked(bool(self.options.get(key, True)))
            layout.addWidget(cb)
            self.checkboxes[key] = cb

        layout.addStretch(1)

        btn_layout = QHBoxLayout()
        save_btn = QPushButton("Save")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self.save_and_close)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)

        btn_layout.addWidget(save_btn)
        btn_layout.addWidget(cancel_btn)
        layout.addLayout(btn_layout)

    def save_and_close(self):
        self.options["theme"] = self.theme_combo.currentData() or "system"
        for key, cb in self.checkboxes.items():
            self.options[key] = cb.isChecked()

        bridge_call("save_personalisation_options", _theme_save_personalisation_options, self.options, self.config)
        self.accept()



PlayerDataOptionsDialog = PersonalisationDialog



class XboxFriendsDialog(QDialog):
    """Display the signed-in user's Xbox Live friends with online status and current game/activity."""

    def __init__(self, friends: list[dict], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Xbox Friends")
        self.setMinimumSize(380, 420)
        self.resize(420, 480)
        self._friends = list(friends or [])

        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)

        online_cnt = sum(1 for f in self._friends if str(f.get("presence_state") or "").lower() == "online")
        hdr = QLabel(f"Xbox Live Friends — {online_cnt} online / {len(self._friends)} total")
        hdr.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        v.addWidget(hdr)

        search_edit = QtWidgets.QLineEdit()
        search_edit.setPlaceholderText("Filter friends by gamertag or game...")
        v.addWidget(search_edit)

        list_w = QtWidgets.QListWidget()
        v.addWidget(list_w, stretch=1)

        def _populate(q: str = ""):
            list_w.clear()
            ql = q.strip().lower()
            shown = 0
            for fr in self._friends:
                gt = str(fr.get("gamertag") or "").strip()
                pstate = str(fr.get("presence_state") or "Offline").strip()
                ptext = str(fr.get("presence_text") or pstate).strip()
                if ql and ql not in gt.lower() and ql not in ptext.lower():
                    continue
                dot = "●"
                item = QtWidgets.QListWidgetItem(f"{dot}  {gt} — {ptext}")
                if pstate.lower() == "online":
                    item.setForeground(QtGui.QColor("#32CD32"))
                elif pstate.lower() == "away":
                    item.setForeground(QtGui.QColor("#FFB347"))
                else:
                    item.setForeground(QtGui.QColor("#999999"))
                list_w.addItem(item)
                shown += 1
            if shown == 0:
                empty = QtWidgets.QListWidgetItem("No Xbox friends found." if not ql else "No matching friends.")
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
                list_w.addItem(empty)

        search_edit.textChanged.connect(_populate)
        _populate()

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        v.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)


class ProfileBannerWidget(QWidget):
    def __init__(self, auth_data, parent=None, progress_callback=None):
        super().__init__(parent)
        self.auth_data = auth_data

        self.config = load_launcher_config()
        self.options = bridge_call("load_personalisation_options", _theme_load_personalisation_options, self.config)
        self.gs_label = None

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 5)
        main_layout.setSpacing(5)

        top_layout = QHBoxLayout()

        # 1. Fetch textures and generate HTML
        textures = fetch_player_textures(get_active_profile_id(), auth_data.get('mc_uuid'), auth_data.get('xbox_gamerpic_url'), progress_callback)
        self._textures = textures

        # 2. Left: 3D Skin Renderer and Change Skin button
        _, _web_widgets = import_qt_webengine()
        QWebEngineView = _web_widgets.QWebEngineView
        self.left_widget = QWidget()
        left_layout = QVBoxLayout(self.left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.web_view = QWebEngineView()
        self.web_view.setFixedSize(200, 180)
        self.custom_page, _ = _configure_skin_webview(self.web_view)

        self.html_url = textures.get('html_url')
        self._skin_loaded = False
        self._skin_retry_done = False
        self._game_paused = False
        if self.html_url:
            self.web_view.loadFinished.connect(self._on_load_finished)
            if self.options.get("show_3d_skin", True):
                self._load_skin_viewer()
        self.web_view.setVisible(self.options.get("show_3d_skin", True))
        left_layout.addWidget(self.web_view)

        left_layout.addSpacing(0)  # Fixed missing button
        
        self.change_skin_btn = QPushButton("Change Skin/Cape")
        self.change_skin_btn.setFixedWidth(150)
        self.change_skin_btn.clicked.connect(self.open_change_skin_dialog)
        self.change_skin_btn.setVisible(self.options.get("show_change_skin_btn", True))
        left_layout.addWidget(self.change_skin_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        top_layout.addWidget(self.left_widget)

        # 3. Center: Minecraft Username & Personalisation
        self.center_widget = QWidget()
        center_layout = QVBoxLayout(self.center_widget)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.options_btn = QPushButton("Personalisation")
        self.options_btn.setFixedSize(135, 26)
        self.options_btn.clicked.connect(self.open_personalisation)
        
        btn_layout = QHBoxLayout()
        btn_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_layout.addWidget(self.options_btn)
        center_layout.addLayout(btn_layout)

        self.java_info_widget = QWidget()
        java_layout = QVBoxLayout(self.java_info_widget)
        java_layout.setContentsMargins(0, 0, 0, 0)
        java_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        mc_name_layout = QHBoxLayout()
        mc_name_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        mc_name = QLabel(auth_data.get('mc_username', 'Unknown'))
        mc_name.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        mc_name_layout.addWidget(mc_name)

        mc_logo_path = get_image_path("minecraft-logo.svg")
        if os.path.exists(mc_logo_path):
            mc_logo = QLabel()
            mc_logo.setFixedSize(32, 32)
            mc_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mc_logo_pix = _render_svg_pixmap(mc_logo_path, 32, 32, widget=mc_logo)
            if not mc_logo_pix.isNull():
                mc_logo.setPixmap(mc_logo_pix)
            mc_name_layout.addWidget(mc_logo)

        java_layout.addLayout(mc_name_layout)

        mc_uuid = auth_data.get('mc_uuid', '')
        locator_color = calculate_locator_bar_color(mc_uuid) if mc_uuid else auth_data.get('locator_bar_color', '#FFFFFF')
        color_label = QLabel(f"Your locator bar color is: {locator_color}")
        color_label.setFont(QFont("Segoe UI", 9))
        java_layout.addWidget(color_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.waypoint_status_label = QLabel("Waypoint: Square (0 blocks | 0-179)")
        self.waypoint_status_label.setFont(QFont("Segoe UI", 8))
        self.waypoint_status_label.setStyleSheet("color: #666666;")
        self.waypoint_status_label.setVisible(self.options.get("show_locator_bar", True))
        java_layout.addWidget(self.waypoint_status_label, alignment=Qt.AlignmentFlag.AlignCenter)

        self.java_info_widget.setVisible(self.options.get("show_java_profile", True))
        center_layout.addWidget(self.java_info_widget)

        top_layout.addWidget(self.center_widget, stretch=1)

        # 4. Right: Xbox Info
        self.right_widget = QWidget()
        right_layout = QHBoxLayout(self.right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        xbox_info_layout = QVBoxLayout()
        xbox_info_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        xbox_info_layout.setSpacing(0)
        xbox_info_layout.setContentsMargins(0, 0, 10, 0)

        gt_row = QHBoxLayout()
        gt_row.setAlignment(Qt.AlignmentFlag.AlignRight)
        gt_row.setSpacing(4)
        self.xbox_logo = QLabel()
        self.xbox_logo.setFixedSize(18, 18)
        self.xbox_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.xbox_logo.setVisible(False)
        gt_row.addWidget(self.xbox_logo)

        xbox_name = QLabel(auth_data.get('xbox_gamertag', ''))
        xbox_name.setFont(QFont("Segoe UI", 12))
        gt_row.addWidget(xbox_name)
        xbox_info_layout.addLayout(gt_row)

        gs_row = QHBoxLayout()
        gs_row.setAlignment(Qt.AlignmentFlag.AlignRight)
        gs_row.setSpacing(4)
        self.gs_logo = None
        gamerscore_val = auth_data.get('xbox_gamerscore')
        if gamerscore_val:
            self.gs_logo = QLabel()
            self.gs_logo.setFixedSize(14, 14)
            self.gs_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.gs_logo.setVisible(False)
            gs_row.addWidget(self.gs_logo)
            
            self.gs_label = QLabel(gamerscore_val)
            self.gs_label.setFont(QFont("Segoe UI", 10))
            gs_row.addWidget(self.gs_label)
            xbox_info_layout.addLayout(gs_row)
        self._refresh_theme_icons(get_effective_is_dark())
            
        presence = auth_data.get('xbox_presence_state', 'Offline')
        
        status_row = QHBoxLayout()
        status_row.setAlignment(Qt.AlignmentFlag.AlignRight)
        status_row.setSpacing(6)
        
        self.status_dot = QLabel()
        self.status_dot.setFixedSize(10, 10)
        
        status_color = "#32CD32" if presence == "Online" else "#AAAAAA"
        self.status_dot.setStyleSheet(f"background-color: {status_color}; border-radius: 5px;")
        status_row.addWidget(self.status_dot)
        
        self.status_label_text = QLabel(presence)
        self.status_label_text.setStyleSheet("color: #555555;")
        status_row.addWidget(self.status_label_text)
        
        xbox_info_layout.addLayout(status_row)

        self._xbox_friends = list(auth_data.get("xbox_friends") or [])
        online_friends = sum(
            1 for f in self._xbox_friends if str(f.get("presence_state") or "").lower() == "online"
        )
        friends_txt = (
            f"Friends: {online_friends} online ({len(self._xbox_friends)})"
            if self._xbox_friends
            else "Friends: 0"
        )
        self.friends_btn = QPushButton(friends_txt)
        self.friends_btn.setFlat(True)
        self.friends_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.friends_btn.setToolTip("View Xbox Live friends and what they are playing")
        self.friends_btn.setStyleSheet("text-align: right; border: none; padding: 0px; font-size: 11px;")
        self.friends_btn.clicked.connect(self._open_friends_dialog)
        self.friends_btn.setVisible(bool(self.options.get("show_xbox_friends", True)))
        xbox_info_layout.addWidget(self.friends_btn, alignment=Qt.AlignmentFlag.AlignRight)

        right_layout.addLayout(xbox_info_layout)

        if textures.get('gamerpic'):
            pic_label = QLabel()
            pixmap = QPixmap(textures['gamerpic'])
            if not pixmap.isNull():
                tx_mode = Qt.TransformationMode.FastTransformation if max(pixmap.width(), pixmap.height()) < 50 else Qt.TransformationMode.SmoothTransformation
                pixmap = pixmap.scaled(50, 50, Qt.AspectRatioMode.KeepAspectRatio, tx_mode)
            pic_label.setPixmap(pixmap)
            right_layout.addWidget(pic_label)

        self.right_widget.setVisible(self.options.get("show_xbox_profile", True))
        top_layout.addWidget(self.right_widget)
        main_layout.addLayout(top_layout)
        
        # 5. Bottom: Interactive Locator Bar spanning full width
        def _on_locator_status(text):
            if hasattr(self, 'waypoint_status_label') and self.waypoint_status_label:
                self.waypoint_status_label.setText(text)
                win = self.window()
                if hasattr(win, 'update_window_size'):
                    win.update_window_size()

        self.locator_bar = LocatorBarWidget(
            locator_color,
            status_callback=_on_locator_status
        )
        show_loc = self.options.get("show_locator_bar", True)
        self.locator_bar.setVisible(show_loc)
        if not show_loc:
            self.locator_bar.pause()
        main_layout.addWidget(self.locator_bar)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.apply_theme(get_effective_is_dark())

    def _open_friends_dialog(self):
        dlg = XboxFriendsDialog(self._xbox_friends, self)
        dlg.exec()

    def _load_skin_viewer(self):
        if getattr(self, "_game_paused", False) or not self.html_url or not getattr(self, "web_view", None):
            return
        bg_hex = get_theme_window_bg_hex()
        try:
            self.web_view.page().setBackgroundColor(QColor(bg_hex))
        except Exception:
            pass
        base_url = QUrl.fromLocalFile(self.html_url)
        query = QUrlQuery()
        textures = getattr(self, "_textures", {}) or {}
        if textures.get("skin"):
            query.addQueryItem("skin", textures["skin"])
        if textures.get("cape"):
            query.addQueryItem("cape", textures["cape"])
        query.addQueryItem("bg", bg_hex)
        base_url.setQuery(query)
        self._skin_loaded = True
        self.web_view.load(base_url)

    def _set_themed_svg_label(self, label: Optional[QLabel], light_rel: str, dark_rel: str, width: int, height: int, is_dark: bool):
        if label is None:
            return
        icon_path = _get_themed_svg_path(light_rel, dark_rel, is_dark=is_dark)
        pix = _render_svg_pixmap(icon_path, width, height, widget=label) if os.path.exists(icon_path) else QPixmap()
        if not pix.isNull():
            label.setPixmap(pix)
            label.setVisible(True)
        else:
            label.clear()
            label.setVisible(False)

    def _refresh_theme_icons(self, is_dark: bool):
        self._set_themed_svg_label(
            getattr(self, "xbox_logo", None),
            "xbox-black.svg",
            "xbox-white.svg",
            18,
            18,
            is_dark,
        )
        self._set_themed_svg_label(
            getattr(self, "gs_logo", None),
            "xbox-gamerscore.svg",
            "xbox-gamerscore-white.svg",
            14,
            14,
            is_dark,
        )

    def apply_theme(self, is_dark: bool):
        secondary = "#b0b0b0" if is_dark else "#666666"
        presence_color = "#c0c0c0" if is_dark else "#555555"
        if getattr(self, "waypoint_status_label", None):
            self.waypoint_status_label.setStyleSheet(f"color: {secondary};")
        if getattr(self, "gs_label", None):
            self.gs_label.setStyleSheet(f"color: {secondary};")
        if getattr(self, "status_label_text", None):
            self.status_label_text.setStyleSheet(f"color: {presence_color};")
        if getattr(self, "friends_btn", None):
            link_col = "#68b5ff" if is_dark else "#0066cc"
            self.friends_btn.setStyleSheet(
                f"QPushButton {{ text-align: right; border: none; padding: 0px; font-size: 11px; color: {link_col}; background: transparent; }}"
                "QPushButton:hover { text-decoration: underline; }"
            )
        self._refresh_theme_icons(is_dark)

        bg_hex = get_theme_window_bg_hex(is_dark)
        if getattr(self, "web_view", None) and self.web_view.page():
            try:
                self.web_view.page().setBackgroundColor(QColor(bg_hex))
            except Exception:
                pass
            if getattr(self, "_skin_loaded", False) and not getattr(self, "_game_paused", False):
                try:
                    self.web_view.page().runJavaScript(
                        f"window.setViewerBackground && window.setViewerBackground('{bg_hex}');"
                        "window.__syncViewerSize && window.__syncViewerSize();"
                    )
                except RuntimeError:
                    pass

    def showEvent(self, event):
        super().showEvent(event)
        if (
            not getattr(self, "_game_paused", False)
            and getattr(self, "web_view", None)
            and self.web_view.isVisible()
            and self.web_view.page()
        ):
            _safe_widget_delay(
                self,
                60,
                lambda: (
                    self.web_view.page().runJavaScript("window.__syncViewerSize && window.__syncViewerSize();")
                    if not getattr(self, "_game_paused", False) and getattr(self, "web_view", None) and self.web_view.page()
                    else None
                ),
            )

    def minimumSizeHint(self):
        return self.sizeHint()

    def sizeHint(self):
        top_h = 0
        show_skin = self.options.get("show_3d_skin", True)
        show_btn = self.options.get("show_change_skin_btn", True)
        if show_skin:
            top_h = max(top_h, 180 + (34 if show_btn else 0))
        elif show_btn:
            top_h = max(top_h, 34)

        if self.options.get("show_java_profile", True):
            top_h = max(top_h, 110)
        else:
            top_h = max(top_h, 35)

        if self.options.get("show_xbox_profile", True):
            top_h = max(top_h, 82 if self.options.get("show_xbox_friends", True) else 65)

        total_h = top_h
        if self.options.get("show_locator_bar", True):
            total_h += 54 + 5

        total_h += 16  # top (10) and bottom (5) layout margins + 1px buffer

        left_w = 200 if show_skin else (155 if show_btn else 0)
        right_w = 0
        if hasattr(self, "right_widget") and self.right_widget and self.options.get("show_xbox_profile", True):
            right_w = max(180, self.right_widget.sizeHint().width())
        text_w = 220
        if hasattr(self, 'waypoint_status_label') and self.waypoint_status_label and self.waypoint_status_label.isVisible():
            txt = self.waypoint_status_label.text()
            fm = self.waypoint_status_label.fontMetrics()
            tw = fm.horizontalAdvance(txt) if hasattr(fm, 'horizontalAdvance') else fm.width(txt)
            text_w = max(text_w, tw + 16)
        w = max(610, left_w + text_w + right_w + 32)
        return QtCore.QSize(w, total_h)

    def open_personalisation(self):
        dialog = PersonalisationDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.config = load_launcher_config()
            self.options = bridge_call("load_personalisation_options", _theme_load_personalisation_options, self.config)
            win = self.window()
            if hasattr(win, "apply_theme"):
                win.apply_theme()
            else:
                self.apply_theme(get_effective_is_dark())
            self.update_visibility()

    def open_player_data_options(self):
        self.open_personalisation()

    def update_visibility(self):
        paused = getattr(self, "_game_paused", False)
        show_skin = self.options.get("show_3d_skin", True)
        want_skin_visible = show_skin and not paused
        if want_skin_visible and not getattr(self, "_skin_loaded", False):
            self._load_skin_viewer()
        if self.web_view.isVisible() != want_skin_visible:
            self.web_view.setVisible(want_skin_visible)
        if want_skin_visible and self.web_view.page():
            _safe_widget_delay(
                self,
                50,
                lambda: (
                    self.web_view.page().runJavaScript("window.__syncViewerSize && window.__syncViewerSize();")
                    if not getattr(self, "_game_paused", False) and getattr(self, "web_view", None) and self.web_view.page()
                    else None
                ),
            )

        if hasattr(self, 'skin_spacer'):
            self.skin_spacer.changeSize(1, -30 if show_skin else 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            self.left_widget.layout().invalidate()

        self.change_skin_btn.setVisible(self.options.get("show_change_skin_btn", True))
        self.java_info_widget.setVisible(self.options.get("show_java_profile", True))
        self.right_widget.setVisible(self.options.get("show_xbox_profile", True))
        show_loc = self.options.get("show_locator_bar", True)
        self.locator_bar.setVisible(show_loc)
        if hasattr(self.locator_bar, "set_paused"):
            self.locator_bar.set_paused(paused or not show_loc)
        if hasattr(self, 'waypoint_status_label') and self.waypoint_status_label:
            self.waypoint_status_label.setVisible(show_loc)

        window = self.window()
        if hasattr(window, 'update_window_size'):
            window.update_window_size()

    def pause_for_game(self):
        """Stop the 3D skin renderer process and Locator Bar timers while gaming/fullscreen."""
        if getattr(self, "_game_paused", False):
            return
        self._game_paused = True
        seq = getattr(self, "_lifecycle_seq", 0) + 1
        self._lifecycle_seq = seq
        if getattr(self, "locator_bar", None) and hasattr(self.locator_bar, "pause"):
            self.locator_bar.pause()
        if getattr(self, "web_view", None):
            page = None
            try:
                page = self.web_view.page()
                if page:
                    page.runJavaScript("window.pauseViewer && window.pauseViewer();")
            except Exception:
                pass
            try:
                # Hide view before discarding so Qt WebEngine permits LifecycleState.Discarded
                self.web_view.setVisible(False)
                if page and hasattr(page, "setVisible"):
                    page.setVisible(False)
            except Exception:
                pass
            try:
                _web_core, _ = import_qt_webengine()
                QWebEnginePage = _web_core.QWebEnginePage
                if page and hasattr(QWebEnginePage, "LifecycleState") and hasattr(page, "setLifecycleState"):
                    page.setLifecycleState(QWebEnginePage.LifecycleState.Discarded)
                    if page.lifecycleState() != QWebEnginePage.LifecycleState.Discarded:
                        page.setLifecycleState(QWebEnginePage.LifecycleState.Frozen)
                        _safe_widget_delay(
                            self,
                            0,
                            lambda p=page, s=self, expected_seq=seq: (
                                p.setLifecycleState(QWebEnginePage.LifecycleState.Discarded)
                                if getattr(s, "_game_paused", False) and getattr(s, "_lifecycle_seq", 0) == expected_seq and p
                                else None
                            ),
                        )
            except Exception:
                pass

    def resume_from_game(self):
        """Restore the 3D skin viewer and Locator Bar timers when returning from a game."""
        if not getattr(self, "_game_paused", False):
            return
        self._game_paused = False
        seq = getattr(self, "_lifecycle_seq", 0) + 1
        self._lifecycle_seq = seq
        show_loc = self.options.get("show_locator_bar", True)
        if getattr(self, "locator_bar", None) and hasattr(self.locator_bar, "set_paused"):
            self.locator_bar.setVisible(show_loc)
            self.locator_bar.set_paused(not show_loc)
            if show_loc:
                _safe_widget_delay(
                    self,
                    80,
                    lambda s=self, expected_seq=seq: (
                        s.locator_bar.set_paused(False)
                        if not getattr(s, "_game_paused", False)
                        and getattr(s, "_lifecycle_seq", 0) == expected_seq
                        and getattr(s, "locator_bar", None)
                        and s.options.get("show_locator_bar", True)
                        else None
                    ),
                )
        show_skin = self.options.get("show_3d_skin", True)
        if getattr(self, "web_view", None):
            try:
                self.web_view.setVisible(show_skin)
                page = self.web_view.page()
                if page and hasattr(page, "setVisible"):
                    page.setVisible(show_skin)
                _web_core, _ = import_qt_webengine()
                QWebEnginePage = _web_core.QWebEnginePage
                if page and hasattr(QWebEnginePage, "LifecycleState") and hasattr(page, "setLifecycleState"):
                    page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
            except Exception:
                pass
            if show_skin and self.html_url:
                self._skin_loaded = False
                self._skin_retry_done = False
                _safe_widget_delay(
                    self,
                    0,
                    lambda s=self, expected_seq=seq: (
                        s._load_skin_viewer()
                        if not getattr(s, "_game_paused", False) and getattr(s, "_lifecycle_seq", 0) == expected_seq
                        else None
                    ),
                )

    def cleanup(self):
        if getattr(self, "_cleaned_up", False):
            return
        self._cleaned_up = True
        if getattr(self, "locator_bar", None) and hasattr(self.locator_bar, "pause"):
            try:
                self.locator_bar.pause()
            except Exception:
                pass
        if hasattr(self, 'web_view') and self.web_view:
            try:
                page = self.web_view.page()
                if page:
                    page.runJavaScript("window.pauseViewer && window.pauseViewer();")
                self.web_view.setPage(None)
                if page:
                    page.deleteLater()
            except Exception:
                pass

    def _on_load_finished(self, ok):
        bg_hex = get_theme_window_bg_hex()
        if getattr(self, "_game_paused", False):
            return
        if not ok:
            if not getattr(self, "_skin_retry_done", False) and self.options.get("show_3d_skin", True):
                self._skin_retry_done = True
                _safe_widget_delay(self, 250, self._load_skin_viewer)
            return

        if getattr(self, "web_view", None) and self.web_view.page():
            config = load_launcher_config()
            anim = config.get("main_animation", "idle")
            spin = config.get("main_spin", True)

            js = get_animation_js(anim)
            spin_val = 'true' if spin else 'false'
            sync_js = f"""
            (function() {{
                if (window.resumeViewer) window.resumeViewer();
                if (window.setViewerBackground) window.setViewerBackground('{bg_hex}');
                if (window.__syncViewerSize) window.__syncViewerSize();
                function applySpin() {{
                    if (window.skinViewer && window.skinViewer.playerObject) {{
                        window.skinViewer.autoRotate = {spin_val};
                    }} else {{
                        setTimeout(applySpin, 50);
                    }}
                }}
                applySpin();
            }})();
            """
            self.web_view.page().runJavaScript(sync_js)
            if js:
                self.web_view.page().runJavaScript(js)

    def open_change_skin_dialog(self):
        dialog = ChangeSkinDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Overwrite cache with the new skin/cape to instantly update preview seamlessly via JS
            import shutil
            import os
            import time
            import re
            
            cache_dir = str(_get_cache_root() / get_active_profile_id())
            os.makedirs(cache_dir, exist_ok=True)
            
            if dialog.original_skin_path:
                shutil.copy(dialog.original_skin_path, os.path.join(cache_dir, "skin.png"))
                
            # Copy cape if it was previewed
            if getattr(dialog, "preview_cape_path", None):
                shutil.copy(os.path.join(cache_dir, dialog.preview_cape_path), os.path.join(cache_dir, "cape.png"))
            elif dialog.cape_combo.currentData() is None:
                if os.path.exists(os.path.join(cache_dir, "cape.png")):
                    os.remove(os.path.join(cache_dir, "cape.png"))
                    
            # Use Javascript to update via Data URIs
            import base64
            s_data = ""
            if os.path.exists(os.path.join(cache_dir, "skin.png")):
                with open(os.path.join(cache_dir, "skin.png"), "rb") as f:
                    s_data = "data:image/png;base64," + base64.b64encode(f.read()).decode('utf-8')

            c_data = ""
            if os.path.exists(os.path.join(cache_dir, "cape.png")):
                with open(os.path.join(cache_dir, "cape.png"), "rb") as f:
                    c_data = "data:image/png;base64," + base64.b64encode(f.read()).decode('utf-8')

            config = load_launcher_config()
            anim = config.get("main_animation", "idle")
            spin = config.get("main_spin", True)
            back_eq = "elytra" if anim == "fly" else "cape"

            model = "slim" if dialog.is_slim else "default"
            js = f"""
            if (window.skinViewer) {{
                if ("{s_data}") window.skinViewer.loadSkin("{s_data}", {{ model: "{model}" }});
                if ("{c_data}") {{
                    window.hasCapeLoaded = true;
                    window.skinViewer.loadCape("{c_data}", {{ backEquipment: "{back_eq}" }});
                }} else {{
                    window.hasCapeLoaded = false;
                    window.skinViewer.loadCape(null);
                    if (window.skinViewer.playerObject) {{
                        window.skinViewer.playerObject.backEquipment = null;
                        if (window.skinViewer.playerObject.cape) window.skinViewer.playerObject.cape.visible = false;
                    }}
                }}
            }}
            """
            self.web_view.page().runJavaScript(js)
            
            anim_js = get_animation_js(anim)
            spin_val = 'true' if spin else 'false'
            spin_js = f"""
            (function() {{
                function applySpin() {{
                    if (window.skinViewer && window.skinViewer.playerObject) {{
                        window.skinViewer.autoRotate = {spin_val};
                    }} else {{
                        setTimeout(applySpin, 50);
                    }}
                }}
                applySpin();
            }})();
            """
            
            self.web_view.page().runJavaScript(anim_js)
            self.web_view.page().runJavaScript(spin_js)

