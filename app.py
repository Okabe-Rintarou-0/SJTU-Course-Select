import sys
import time
import configparser
import base64
from threading import Thread
from typing import Optional, List

import pysjtu
from PyQt5 import QtWidgets
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtWidgets import QMessageBox
from pysjtu.exceptions import LoginException, FullCapacityException
from pysjtu.models import SelectionSector, SelectionClass

from ui import LoginDialog, CourseSelectionWindow


class App:
    def __init__(self):
        self.daemon_map: dict = dict()
        self.app = QtWidgets.QApplication(sys.argv)
        self.cli: Optional[pysjtu.Client] = None
        self.selection_window: Optional[CourseSelectionWindow] = None
        self.sector: Optional[SelectionSector] = None
        self.selected_courses: List[SelectionClass] = []
        self.keyword: str = ""
        self.config = configparser.ConfigParser()
        self.config_file = 'config.ini'
    
    def load_credentials(self):
        """从配置文件加载凭据"""
        try:
            self.config.read(self.config_file)
            if 'credentials' in self.config:
                username_b64 = self.config['credentials'].get('username', '')
                password_b64 = self.config['credentials'].get('password', '')
                if username_b64 and password_b64:
                    username = base64.b64decode(username_b64).decode()
                    password = base64.b64decode(password_b64).decode()
                    return username, password
        except Exception as e:
            print(f"无法加载配置文件: {e}")
        return "", ""
    
    def save_credentials(self, username, password):
        """将凭据保存到配置文件"""
        if 'credentials' not in self.config:
            self.config['credentials'] = {}
        # 使用 Base64 进行简单加密
        self.config['credentials']['username'] = base64.b64encode(username.encode()).decode()
        self.config['credentials']['password'] = base64.b64encode(password.encode()).decode()
        with open(self.config_file, 'w') as configfile:
            self.config.write(configfile)
        print("凭据已保存。")
        
    def clear_credentials(self):
        """从配置文件中清除凭据"""
        try:
            self.config.read(self.config_file)
            if 'credentials' in self.config:
                self.config.remove_section('credentials')
                with open(self.config_file, 'w') as configfile:
                    self.config.write(configfile)
                print("已清除保存的凭据。")
        except Exception as e:
            print(f"清除凭据时出错: {e}")

    @staticmethod
    def quit():
        sys.exit(0)

    def handle_login(self):
        login_dialog = LoginDialog()
        saved_username, saved_password = self.load_credentials()
        login_dialog.set_credentials(saved_username, saved_password)
        while True:
            if login_dialog.exec_() == QtWidgets.QDialog.Accepted:
                username, password, remember_me = login_dialog.get_credentials()
                print('用户名:', username)
                try:
                    self.cli = pysjtu.create_client(username=username, password=password, ocr=pysjtu.ocr.NNRecognizer())
                    print('登录成功！')
                    if remember_me:
                        self.save_credentials(username, password)
                    else:
                        self.clear_credentials()
                    return
                except LoginException:
                    print('登陆失败！请检查用户名和密码是否正确。\n若确定无误，可能是验证码识别失败，请重试几次。')
                    # 创建并显示一个警告弹窗
                    msg_box = QMessageBox()
                    msg_box.setIcon(QMessageBox.Warning)
                    msg_box.setText('登录失败!')
                    msg_box.setInformativeText('请检查用户名和密码是否正确。\n若确定无误，可能是验证码识别失败，请重试几次。')
                    msg_box.setWindowTitle('登录错误')
                    msg_box.setStandardButtons(QMessageBox.Ok)
                    msg_box.exec_()
                except Exception as e:
                    print(e)
                    msg_box = QMessageBox()
                    msg_box.setIcon(QMessageBox.Critical)
                    msg_box.setText('发生未知错误')
                    msg_box.setInformativeText(str(e))
                    msg_box.setWindowTitle('严重错误')
                    msg_box.setStandardButtons(QMessageBox.Ok)
                    msg_box.exec_()
            else:
                print('登录已取消！')
                self.quit()

    def fetch_sectors(self):
        sectors = [sector.name for sector in self.cli.course_selection_sectors]
        self.selection_window.add_sectors(sectors)
        self.sector = self.cli.course_selection_sectors[0]

    @staticmethod
    def meet_keyword(klass: SelectionClass, keyword: str) -> bool:
        return keyword in klass.name or keyword in klass.class_name

    def fetch_search_results(self):
        if len(self.keyword) == 0:
            results = self.sector.classes
        else:
            results = list(filter(lambda klass: self.meet_keyword(klass, self.keyword), self.sector.classes))
        self.selection_window.set_search_results(results)

    def change_sector(self, sector: str):
        self.sector = next(filter(lambda s: s.name == sector, self.cli.course_selection_sectors))
        print(self.sector)
        self.clear_selection()
        self.fetch_search_results()

    def search(self, keyword: str):
        print(keyword)
        self.keyword = keyword
        self.fetch_search_results()

    class SelectDaemon(QThread):
        signal = pyqtSignal(SelectionClass)

        def __init__(self, course: SelectionClass):
            self.course = course
            super().__init__()

        def run(self) -> None:
            while not self.course.is_registered():
                time.sleep(5)
                try:
                    print(f"Trying to register {self.course.name}...")
                    self.course.register()  # or klass.drop()
                    print("Succeed, quit")
                    break
                except FullCapacityException:
                    print("Failed, retry.")
                    pass  # retry
                except Exception as e:
                    print(e)  # or handle other exceptions
            print(f"{self.course.name} 的抢课守护线程退出")
            self.signal.emit(self.course)

    def on_select_course(self, course: SelectionClass):
        daemon = App.SelectDaemon(course)
        daemon.signal.connect(self.selection_window.finish_select)
        self.daemon_map[course.name] = daemon
        daemon.start()

    def clear_selection(self):
        self.selection_window.clear_selection()
        for course in self.daemon_map:
            self.daemon_map[course].quit()

    def on_remove_course(self, course: SelectionClass):
        self.daemon_map[course.name].quit()

    def handle_selection(self):
        self.selection_window = CourseSelectionWindow()
        self.selection_window.add_sector_selection_handler(self.change_sector)
        self.selection_window.add_search_handler(self.search)
        self.selection_window.set_on_select_course_handler(self.on_select_course)
        self.selection_window.set_on_remove_course_handler(self.on_remove_course)
        self.fetch_sectors()
        self.selection_window.show()

    def run(self):
        self.handle_login()
        self.handle_selection()
        sys.exit(self.app.exec_())
