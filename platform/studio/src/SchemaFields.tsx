import type {Data} from './api';
import {JsonEditor} from './EditorParts';

/** All schema entry points share the same field editor and source value. */
export default function SchemaFields({value,onChange}:{value:Data;onChange:(value:Data)=>void}){
 return <JsonEditor label="填写项目" guide="json-schema" value={value} onChange={onChange}/>;
}
