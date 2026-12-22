// Added by andrejem (2026): choosing the preset of a scene, favorites first.

import React, {useMemo} from "react";
import HaIcon from "../hass/building_blocks/HaIcon";
import {PresetTile} from "../PresetTile";
import {Translate} from "../../i18n";
import {Preset} from "../../types";
import {presetImage} from "../../tunables";

export const PresetPicker: React.FunctionComponent<{
    t: Translate,
    presets: Array<Preset>,
    favoritePresets: Array<string>,
    presetId: string,
    search: string,
    onSearch: (search: string) => void,
    onPick: (presetId: string) => void
}> = ({t, presets, favoritePresets, presetId, search, onSearch, onPick}) => {
    const pickerPresets = useMemo(() => {
        const q = search.trim().toLowerCase();
        const list = q ? presets.filter(p => p.name.toLowerCase().includes(q)) : presets;
        const fav = list.filter(p => favoritePresets.includes(p.id));
        return [...fav, ...list.filter(p => !favoritePresets.includes(p.id))];
    }, [presets, search, favoritePresets]);

    return (
        <div className={"sp-sheet-body"}>
            <label className={"sp-search"}>
                <HaIcon icon={"mdi:magnify"} size={20}/>
                <input type={"search"} placeholder={t("search")} value={search} onChange={(e) => onSearch(e.target.value)}/>
            </label>
            <div className={"sp-grid small"}>
                {pickerPresets.map(p => (
                    <PresetTile
                        key={"pick_" + p.id}
                        id={p.id}
                        name={p.name}
                        small
                        active={p.id === presetId}
                        imgSrc={presetImage(p)}
                        onClick={onPick}
                    />
                ))}
            </div>
            {pickerPresets.length === 0 && <div className={"sp-secondary"}>{t("no_results")}</div>}
        </div>
    );
};
