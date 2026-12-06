from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QFormLayout,QLineEdit,QDialogButtonBox,QMessageBox
from core import value
from editing import EDIT_FIELDS,save_record

class QsoEditor(QDialog):
    def __init__(self,parent,record,path,snapshot,index):
        super().__init__(parent)
        self.path,self.snapshot,self.index=path,snapshot,index
        self.setWindowTitle('Edit QSO · '+value(record,'CALL'));self.resize(440,520)
        layout=QVBoxLayout(self)
        note=QLabel('Close WSJT-X before saving. A backup of the original log is created automatically.');note.setWordWrap(True);layout.addWidget(note)
        form=QFormLayout();self.inputs={}
        for key,label in EDIT_FIELDS:
            field=QLineEdit(value(record,key));self.inputs[key]=field;form.addRow(label,field)
        layout.addLayout(form)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
    def save(self):
        fields={key:field.text().strip() for key,field in self.inputs.items()}
        for key in ('CALL','MODE','GRIDSQUARE'):fields[key]=fields[key].upper()
        fields['BAND']=fields['BAND'].lower()
        try:self.backup=save_record(self.path,self.snapshot,self.index,fields)
        except (OSError,ValueError,RuntimeError) as e:
            QMessageBox.warning(self,'QSO not saved',str(e));return
        self.accept()
