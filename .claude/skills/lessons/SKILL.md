---
name: lessons
description: 오류 사례 복습·재발 연습·기록 (간격 반복). "오류 사례", "복습", "같은 실수 다시 안 하게", 불러오기·계산 실수를 고친 뒤 기록할 때 사용.
---
# 오류 사례 학습

1. `python -m drawmatch lessons --drill` — 재현 입력이 있는 사례를 실제 코드로 다시 돌린다. 재발(X)이면 원인부터 고친다 (종료코드 1)
2. `python -m drawmatch lessons` — 오늘 복습할 사례의 질문만 보여 준다. 답을 먼저 떠올린 뒤 `--answers`로 확인 (능동적 회상)
3. `python -m drawmatch lessons --review <ID>` (틀렸으면 `--wrong`) — 간격 1→3→7→14→30→60일
4. 새 실수를 고쳤으면 `--add "<무엇이 틀렸나>" --rule "<앞으로의 규칙>" --cause "<원인>" --category 불러오기|계산|도면|내역`
   - 재현 가능한 불러오기 실수는 `drawmatch/lessons.py`의 SEED처럼 probe(행·기대값)를 붙이고 테스트를 추가한다
5. 라벨 학습(`import --learn`)과 N.G 자동 수정은 자동으로 사례에 쌓인다
