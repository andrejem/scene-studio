// Added by andrejem (2026): what every section of the scene editor gets.

import {Translate} from "../../i18n";
import {EditedScene, PatchScene} from "../../sceneDraft";

export type SectionProps = {
    t: Translate,
    scene: EditedScene,
    /** changes some settings of the scene */
    patch: PatchScene,
    /** sections open one by one; closed they say in one line what differs from the default */
    open: boolean,
    onToggle: () => void
};
