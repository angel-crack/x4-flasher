import { Card, CardHeader, Text, makeStyles, tokens } from '@fluentui/react-components';

const useStyles = makeStyles({
  card: { padding: '20px', gap: '14px' },
  num: {
    width: '28px', height: '28px', borderRadius: '50%', display: 'grid', placeItems: 'center',
    backgroundColor: tokens.colorBrandBackground, color: tokens.colorNeutralForegroundOnBrand,
    fontWeight: tokens.fontWeightSemibold, flexShrink: 0,
  },
  // On a phone the action goes under the title, which needs the width.
  head: { '@media (max-width: 560px)': { gridTemplateColumns: 'min-content 1fr', rowGap: '10px', '& .fui-CardHeader__action': { gridColumn: '1 / -1', gridRow: 3, justifySelf: 'start', marginLeft: 0 } } },
  desc: { color: tokens.colorNeutralForeground3 },
});

/** A numbered card with a title, description and optional action on the right. */
export default function Section({ num, icon, title, description, action, children }) {
  const s = useStyles();
  return (
    <Card className={s.card}>
      <CardHeader
        className={s.head}
        image={num ? <span className={s.num}>{num}</span> : icon}
        header={<Text size={500} weight="semibold">{title}</Text>}
        description={description && <Text className={s.desc}>{description}</Text>}
        action={action}
      />
      {children}
    </Card>
  );
}
