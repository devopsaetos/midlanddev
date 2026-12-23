/** @odoo-module **/

import { patch } from "@web/core/utils/patch";
import { registry } from "@web/core/registry";
import { formView } from "@web/views/form/form_view";
import { FormController } from "@web/views/form/form_controller";
import { StaticList } from "@web/model/relational_model/static_list";
import { DynamicList } from "@web/model/relational_model/dynamic_list";

// Guard against undefined slots in records during Odoo 19 paginated x2many discard/onchange.
patch(StaticList.prototype, {
    get editedRecord() {
        return this.records.find((record) => record?.isInEdition);
    },
});

patch(DynamicList.prototype, {
    get editedRecord() {
        return this.records.find((record) => record?.isInEdition);
    },
});

export class ManualSaveFormController extends FormController {
    beforeVisibilityChange() {
        if (!this.model.root.resId) {
            return;
        }
        return super.beforeVisibilityChange(...arguments);
    }

    async beforeLeave({ forceLeave } = {}) {
        if (!this.model.root.resId) {
            return;
        }
        return super.beforeLeave({ forceLeave });
    }

    async beforeUnload(ev) {
        if (!this.model.root.resId) {
            return;
        }
        return super.beforeUnload(ev);
    }
}

registry.category("views").add("manual_save_form", {
    ...formView,
    Controller: ManualSaveFormController,
});
