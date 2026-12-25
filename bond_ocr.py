"""用本机 MaaFgo 附带的离线文字识别模型，只识别指定控件。"""
import json, sys
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort

class Reader:
    def __init__(self, folder):
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=2
        opt.inter_op_num_threads=1
        self.model=ort.InferenceSession(str(folder/'rec.onnx'),opt,providers=['CPUExecutionProvider'])
        self.chars=['']+(folder/'keys.txt').read_text('utf8').splitlines()+[' ']
        assert self.model.get_outputs()[0].shape[-1]==len(self.chars)

    def recognize(self,roi,details=False):
        h,w=roi.shape[:2]
        rw=int(w*48/h+.5)
        frame=np.zeros((1,3,48,max(64,32*((rw+31)//32))),np.float32)
        frame[0,:,:,:rw]=(cv2.resize(roi,(rw,48)).astype(np.float32)/127.5-1).transpose(2,0,1)
        pred=self.model.run(None,{self.model.get_inputs()[0].name:frame})[0][0]
        seq=pred.argmax(1)
        ids=[i for i,x in enumerate(seq) if x and (i==0 or seq[i-1]!=x)]
        text=''.join(self.chars[seq[i]] for i in ids)
        scores=[float(pred[i,seq[i]]) for i in ids]
        if details:
            return text,[round(s,3) for s in scores]
        return text.strip(),round(min(scores or [0]),3)

if __name__=='__main__':
    reader=Reader(Path(sys.argv[1]))
    img=cv2.imdecode(np.frombuffer(sys.stdin.buffer.read(),np.uint8),1)
    print(json.dumps([reader.recognize(img[y:b,x:r],details="--details" in sys.argv[3:]) for x,y,r,b in json.loads(sys.argv[2])]))

