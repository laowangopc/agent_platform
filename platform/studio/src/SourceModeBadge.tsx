import {Tag} from 'antd';
const names:Record<string,string>={LIVE:'业务源数据',MOCK:'模拟数据',REAL:'业务源数据',SYNTHETIC:'合成数据',TEST_ONLY:'测试数据',TEST_FIXTURE:'测试数据',FIXTURE:'测试数据',MIXED:'混合来源',UNKNOWN:'来源未确认',UNVERIFIED:'来源未确认'};
export default function SourceModeBadge({value}:{value:unknown}){const key=String(value||'UNKNOWN').toUpperCase();return <Tag color={['REAL','LIVE'].includes(key)?'blue':['MOCK','SYNTHETIC','TEST_ONLY','TEST_FIXTURE','FIXTURE'].includes(key)?'orange':'default'} title={'来源说明：'+(names[key]||'来源未确认')}>{names[key]||'来源未确认'}</Tag>;}
