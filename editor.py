from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QFormLayout,QLineEdit,QDialogButtonBox,QMessageBox
from core import value
from editing import EDIT_FIELDS,validate

class QsoEditor(QDialog):
    def __init__(self,parent,record,save_temporary):
        super().__init__(parent)
        self.save_temporary=save_temporary
        self.setWindowTitle('Edit QSO · '+value(record,'CALL'));self.resize(440,520)
        layout=QVBoxLayout(self)
        note=QLabel('Changes are saved to a temporary file. The original log stays unchanged until you confirm saving after WSJT-X closes. Export includes your corrections.');note.setWordWrap(True);layout.addWidget(note)
        form=QFormLayout();self.inputs={}
        for key,label in EDIT_FIELDS:
            field=QLineEdit(value(record,key));self.inputs[key]=field;form.addRow(label,field)
        layout.addLayout(form)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Save temporary changes')
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def save(self):
        fields={key:field.text().strip() for key,field in self.inputs.items()}
        for key in ('CALL','MODE','GRIDSQUARE'):fields[key]=fields[key].upper()
        fields['BAND']=fields['BAND'].lower()
        try:
            validate(fields)
            self.save_temporary(fields)
        except (OSError,ValueError,RuntimeError) as e:
            QMessageBox.warning(self,'Temporary changes not saved',str(e));return
        self.accept()
