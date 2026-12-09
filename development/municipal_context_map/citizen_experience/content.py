"""Read reviewed citizen questions and provider-sourced overview display data."""
import json,sqlite3
from contextlib import contextmanager
from pathlib import Path
ROOT=Path(__file__).resolve().parent
DATABASE=ROOT/'data/citizen.sqlite3'

@contextmanager
def connect():
 con=sqlite3.connect(f'file:{DATABASE}?mode=ro',uri=True);con.row_factory=sqlite3.Row
 try:yield con
 finally:con.close()

def questions():
 if not DATABASE.exists():return []
 with connect() as con:
  return [json.loads(x[0]) for x in con.execute('SELECT payload_json FROM citizen_questions ORDER BY position')]

def matches(question,params):
 route=question['route']
 if params.get('municipality')!=route['municipality']:return False
 scope=params.get('scope','')
 if route.get('history'):
  # Match the context store's route precedence, including stale URLs where
  # history and scope disagree. Never attach a question to another matter.
  if scope and not scope.startswith('history:'):return False
  history=scope[8:] if scope.startswith('history:') else params.get('history','')
  return history==route['history']
 if scope and not scope.startswith('record:'):return False
 record=scope[7:] if scope.startswith('record:') else params.get('record')
 return record==route.get('record')

def decorate_context(data,params):
 if not DATABASE.exists():return data
 with connect() as con:
  row=con.execute('SELECT payload_json FROM municipality_overviews WHERE id=?',(data['municipality_id'],)).fetchone()
  data['municipality_overview']=json.loads(row[0]) if row else None
  data['available_map_layers']=[json.loads(x[0]) for x in con.execute('SELECT payload_json FROM map_layers ORDER BY position')]
  data['citizen_question']=None
  if params.get('section')=='municipalities':
   saved=[json.loads(x[0]) for x in con.execute('SELECT payload_json FROM citizen_questions ORDER BY position')]
   candidates=[q for q in saved if matches(q,params)]
   question=next((q for q in candidates if q['id']==params.get('citizen_question')),None)
   if question:data['citizen_question']=question
   # Opening the exact same matter from the story list must retain the saved
   # geographic context. This is an exact route join, not a new semantic link.
   # If future questions on one route disagree, require an explicit selection.
   choices=[question] if question else candidates
   if choices and all(set(q['layer_ids'])==set(choices[0]['layer_ids']) for q in choices):
    data['layers']=[x for x in data['available_map_layers'] if x['id'] in choices[0]['layer_ids']]
    data['map_layer_context']={'source':'selected_question' if question else 'saved_matter_route','question_ids':[q['id'] for q in choices]}
 return data
