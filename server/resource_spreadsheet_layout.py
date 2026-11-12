"""Conservative row sizing for literal spreadsheet data; no silent clipping."""
import math,unicodedata
def row_height(values,widths):
 lines=1
 for value,width in zip(values,widths):
  if value is None:continue
  text=str(value)
  count=sum(max(1,math.ceil(sum(2 if unicodedata.east_asian_width(c) in {'F','W'} else 1 for c in row)/max(width-2,1))) for row in text.split('\n'))
  lines=max(lines,count)
 height=max(24,lines*16+10)
 if height>400:raise ValueError('A cell needs more than the bounded row height; split long text into separate authorized rows')
 return height
