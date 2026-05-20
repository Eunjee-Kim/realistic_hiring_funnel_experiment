import pandas as pd

p = 'candidate_pool_annotated.csv'
df = pd.read_csv(p, encoding='utf-8')

if 'shorts_video_id.1' in df.columns:
    df['shorts_video_id'] = df['shorts_video_id'].fillna('').astype(str)
    df['shorts_video_id.1'] = df['shorts_video_id.1'].fillna('').astype(str)
    mask = df['shorts_video_id'].str.strip() == ''
    df.loc[mask, 'shorts_video_id'] = df.loc[mask, 'shorts_video_id.1']
    df = df.drop(columns=['shorts_video_id.1'])
    df.to_csv(p, index=False, encoding='utf-8')
    print('normalized duplicate shorts columns')
else:
    print('no duplicate shorts column present')
