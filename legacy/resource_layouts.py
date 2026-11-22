"""Bounded text layout; never drops authorized presentation content."""
def presentation_pages(value):
 pages=[]
 for source_index,slide in enumerate(value['slides'],1):
  title=str(slide['title']);titles=[title[i:i+30] for i in range(0,len(title),30)]
  rows=[str(text)[i:i+34] for text in slide['bullets'] for i in range(0,len(str(text)),34)]
  top=max(210,110+42*len(titles));capacity=max(1,(638-top)//44+1)
  for start in range(0,len(rows),capacity):
   pages.append({'titleLines':titles,'rows':rows[start:start+capacity],'bodyTop':top,'sourceSlide':source_index,'continuation':start>0})
 if len(pages)>48:raise ValueError('Content needs more than 48 rendered slides; split this task before execution')
 return pages
