# Ideas to revisit tomorrow

## 1. ���ܵ����� (Emotional Continuity)

������ʵ���䣬��δ洢�ͼ����¼���ʱ��"����"��

���л�����
- `EmotionalState` (valence/arousal/dominance/certainty/social_orientation)
- `PerceptionOutput.emotional_state` ��Ƕ�� event pipeline
- `ImpressionMemory` ���� `core_values`, `recurring_topics` �ȳ��� profile

����
- **����������**���� EmotionalState 5 άתΪ���� �� ���� cognitive_embeddings��item_type="feeling"��
- **��������**��wander/spread ʱ�� valence ���ƶ���Ȩ �� "���ϴ�����������...�о������ں���"
- **����˥������**��valence ��ʱ�侵��ת��������������汣�֣��� decay_manager �ѿɰ� category �� lambda

## 2. ���˼��� �� ��ͬ���� + ����ռ�

AI �����ռ� �� ���������

| ���� | ���λ�� | ���� |
|:---|------|------|
| �û�˽�ܼ��� | summary_store (user_id="����") | ����ģ�� |
| AI ���û��Ļ������� | summary_store (user_id="shared") | ˫�ӽǴ洢����� source_event_ids ���ַ��� |
| AI �����ռ���"�ɳ�"��¼ | �±�: world_memories | �����ڶԻ������� NPC ������ |
| �ռ�״̬���� | �±�: world_state | ��ֵ�ԣ���Ǩ�ơ��ɻط� |

���飺**����"��ͬ����"���࣬������ summary/user_id �ֶ�����ֵ��"����","reverie"��**��New table for world-level state only.

## 3. Breath vs Wander �ص�

��ǰ breath �� wander ��������������·����
- breath �� memory_query.active_memory_query �� bucket_mgr (text search) + old embedding_engine
- wander �� topic_mixer.run_wander �� cognitive_store + cognitive_embedding (vector wander)

�ص��㣺���߶���"����"��������Դ��ͬ��breath ������Ͱ��text match����wander ���� cognitive store��vector����

��Ҫ�� breath �ļ�����Ǩ�Ƶ� cognitive_store������ `/api/breath` �˵㲻�䡣
