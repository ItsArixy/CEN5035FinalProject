import PySimpleGUI as sg
import app
sg.theme("DarkGrey5")
sg.set_options(font=("Helvetica", 12), button_element_size=(10, 1))
sg.Window(title="Stock Data Fetcher", layout=[[]], margins=(10, 10), resizable=True, finalize=True)