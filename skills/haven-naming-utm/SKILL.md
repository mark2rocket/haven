---
name: haven-naming-utm
description: "네이밍·UTM: Haven 플레이북 tracking.build 로 가는 안내. 캠페인·광고 이름과 UTM 주소 표를 만들어 달라는 요청."
version: 1.0.0
author: Haven
metadata:
  hermes:
    tags: [haven, marketing]
  haven:
    title: 네이밍·UTM
    playbook: tracking.build
---

# 네이밍·UTM

Haven의 `tracking.build` 플레이북을 부르는 안내다. 품질 규칙과 검사는 이 글이 아니라 플레이북에 있다.

## 언제 쓰나

캠페인·광고 이름과 UTM 주소 표를 만들어 달라는 요청.

## 하는 일

- 채팅에서 CMO가 `haven_start` 로 시작한다.
- Haven이 시작할 때 운용 방식에 따라 담당을 정한다. 선행 조건이나 권한 때문에 시작할 수 없으면 그 까닭을 사용자에게 그대로 전한다.
- 단계의 순서, 검사, 재시도는 실행기가 정한다. 단계를 건너뛰거나 결과를 대화로 대신 쓰지 않는다.

## 사용자에게 먼저 확인할 것

- 표에 넣을 줄(채널, 목적, 랜딩 주소 등 `items`)
- 이미 승인된 소재의 코드를 연결할지

## 하지 않는 것

- 플레이북 없이 같은 산출물을 대화로 지어내지 않는다. 대화로 쓴 것은 미검증이고 승인 상태가 될 수 없다.
- 수와 계약 값(어휘, 글자 수, 이름 규칙)을 이 글이나 기억에서 가져오지 않는다. 원본은 프로젝트의 계약과 플레이북이다.
