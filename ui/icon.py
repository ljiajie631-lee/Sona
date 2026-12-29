from PIL import Image,ImageDraw
im=Image.new("RGBA",(1024,1024))
p=ImageDraw.Draw(im)
p.rounded_rectangle((36,36,988,988),226,fill="#52657c")
for y in range(48,977):
    import math
    x=round(262-math.sqrt(214**2-min(214,max(0,262-y,y-762))**2))
    v=(1-(y-48)/928)**2
    p.line((x,y,1024-x,y),fill=(21+int(47*v),29+int(54*v),41+int(61*v)))
p.rounded_rectangle((48,48,976,976),214,outline="#8594a7",width=7)
for j,h in enumerate((7,14,21,11,16,7)):
    x=222+j*116
    p.rounded_rectangle((x-39,512-h*14,x+39,512+h*14),39,fill="#c6e3ff")
im.save("sona.ico",sizes=[(s,s) for s in (16,20,24,32,40,48,64,128,256)])
